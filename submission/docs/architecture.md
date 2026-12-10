# Architecture

## Two independent pipelines sharing one vector database

```mermaid
flowchart LR
    subgraph Offline["Offline pipeline (ingestion)"]
        direction TB
        SRC[("data/sample/*.pdf<br/>read-only mount")] --> W1["ingestion-worker x N<br/>parse, chunk, dedupe"]
        W1 --> MAN[("manifest.db<br/>SQLite, atomic claims")]
        W1 -->|"POST /embed (passage)"| EMB
        W1 -->|"upsert vectors + metadata"| QD
    end

    subgraph Online["Online pipeline (query)"]
        direction TB
        USER(("Client")) --> NGX["api-gateway<br/>nginx, least_conn"]
        NGX --> GW["gateway x N<br/>orchestration, abstention"]
        GW -->|"embed (query)"| EMB["embedding x N<br/>bge-small-en-v1.5, CPU"]
        GW -->|"search"| RET["retrieval x N"]
        RET --> QD[("Qdrant cluster<br/>3 nodes, 3 shards,<br/>replication factor 2")]
        GW -->|"generate"| GEN["generation x N<br/>prompt, citations, abstain"]
        GEN -->|"chat completions"| LLM[["LLM API<br/>OpenAI, Groq or Gemini<br/>(mock for infra tests)"]]
        GW -.->|"answer cache"| REDIS[("Redis, optional")]
    end

    subgraph Obs["Monitoring and logging"]
        PROM["Prometheus<br/>scrapes every replica, alerts"]
        GRAF["Grafana<br/>dashboards"]
        LOKI["Loki + Promtail<br/>centralized logs"]
        CAD["cAdvisor<br/>CPU and memory"]
    end
    GW & EMB & RET & GEN & W1 -.->|"/metrics"| PROM
    QD -.-> PROM
    CAD -.-> PROM
    PROM --> GRAF
    LOKI --> GRAF
```

Both pipelines use the same embedding model and the same tokenizer. Indexing uses
passage mode and querying uses query mode with the model's instruction prefix.

## Services

| Service | Role | Scaling | Failure behaviour |
|---|---|---|---|
| `api-gateway` (nginx) | Public entry point, load balancing across gateway replicas | Replicas found through Docker DNS (`resolve`) | Retries another replica on errors and 503s |
| `gateway` (FastAPI) | Validates queries, orchestrates embed, retrieve and generate, applies the abstention rules, writes structured logs | Stateless, N replicas | Returns a graceful 503 JSON body if a stage stays unavailable |
| `embedding` (FastAPI) | Turns text into 384-dimensional vectors on CPU | Stateless, N replicas; callers choose a random replica and fail over | Dead replicas are skipped; the request goes to a healthy one |
| `retrieval` (FastAPI) | Nearest-neighbour search in Qdrant | Stateless, N replicas | Fails over across Qdrant nodes; 503 only when all nodes fail |
| `generation` (FastAPI) | Builds the grounded prompt, calls the LLM, detects abstentions, counts tokens and cost | Stateless, N replicas | Bounded retries with jittered backoff; 503 when the provider is down |
| `ingestion-worker` | Offline pipeline: parse, chunk, embed, upsert, supersede old versions | N workers share the folder; atomic claims prevent double work | Parse errors are recorded as `failed`; outages are `deferred` and retried |
| `qdrant-node-1..3` | Vector database, sharded (3) and replicated (2) | Cluster | One node may fail; replicas keep serving |
| `redis` (optional) | Answer cache | Single instance | Cache errors are ignored; the query still runs |
| `mock-llm` | OpenAI-compatible stand-in for infrastructure tests | 1 | Can inject 503s and latency |
| `prometheus`, `grafana`, `loki`, `promtail`, `cadvisor` | Metrics, dashboards, logs, container resources | 1 each | Monitoring outages do not affect queries |

## Query path (online)

1. The client sends `POST /query`. nginx forwards it to a gateway replica and assigns a request ID.
2. The gateway checks the question length and the optional cache.
3. It embeds the question with a query-mode embedding call.
4. It asks retrieval for the top-k chunks.
5. **Abstention gate 1 (retrieval):** if nothing is returned, or no chunk scores at or above
   `SCORE_THRESHOLD`, it abstains without calling the LLM.
6. It sends the relevant chunks, with source file, pages and section, to generation.
7. **Abstention gate 2 (model):** the prompt tells the model to reply `INSUFFICIENT_CONTEXT` when
   the excerpts do not answer the question. The gateway maps that reply to an abstention.
8. The response carries the answer, citations (document, pages, section, score), timings, and
   an `abstain_reason` when applicable.

## Offline path (ingestion)

1. Each scan hashes every PDF (SHA-256) and claims it in the manifest. The claim is atomic, so two
   workers never index the same content.
2. Parsing rejects files that are not PDFs, encrypted files, and scanned files with no text. Running
   headers and footers are removed.
3. Chunking counts tokens with the embedding model's tokenizer. Chunk size and overlap are
   parameters; each chunk keeps its page range and section.
4. Chunks are embedded in batches and upserted with deterministic IDs (UUIDv5 of collection,
   document hash and chunk index). Re-indexing the same content overwrites rather than duplicates.
5. If the file's path already has an indexed version with a different hash, the old version is
   deleted from Qdrant and marked `superseded` (versioning).
6. The outcome is recorded in the manifest and in metrics.

## Design decisions

- **Two pipelines, one index.** Ingestion writes and queries read, so a long ingestion never blocks
  answers. Each has its own scaling knobs.
- **Qdrant sharding and replication.** The collection is created with 3 shards and replication
  factor 2 (`QDRANT_SHARD_NUMBER`, `QDRANT_REPLICATION_FACTOR`). Clients try the nodes in order.
- **Replica-aware HTTP client.** Docker DNS returns every replica's address for a service name. The
  client resolves them, picks one at random, and fails over on connection errors and 5xx, with
  bounded retries. This gives load balancing without a separate proxy for internal calls.
- **Abstention in two places.** Low similarity scores are a cheap, deterministic signal that
  saves LLM cost. The prompt instruction covers questions that are similar in wording to the
  policies but unanswered by them. Measurements (see the technical report) show that similarity
  alone cannot separate these cases, so the model gate matters.
- **Failures are classified.** A broken PDF is a document problem: it is recorded and not retried
  until the file changes. A dependency outage is an infrastructure problem: the claim is released
  and the document is retried, so a cold start never leaves documents marked as failed.
- **Secrets stay out of the image and the logs.** Keys come from environment variables (`.env`
  locally, Compose secrets or a secret manager in production). The logger drops any field whose
  name looks like a credential.
- **CPU-first.** A 33M-parameter embedding model, a CPU-only PyTorch wheel, and resource limits on
  every container so the stack fits on a laptop or a small VM.

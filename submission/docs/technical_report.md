# Technical Report: Scalable RAG System with RAGOps

Student: Waqar Ali (BSDSF23A027)
Repository: https://github.com/waqi786/rag-ragops
Local verification: API http://localhost:8080/docs, Grafana http://localhost:3000 (not publicly deployed)
Dataset: RAGOps Synthetic Insurance Policy QA Corpus, generated 2026-12-09 (fictional; not UBL)

> The stack was run locally on Docker Desktop on 2026-12-10. Measurements below are infrastructure-only because the LLM is a deterministic mock. RAG quality scores, real-provider costs, fault-injection results and a public live URL are not claimed.

## 1. Summary

We prepared an insurance policy question-answering system with two independent pipelines. An offline
ingestion pipeline parses, chunks, embeds and indexes policy PDFs once, without duplicates. An
online pipeline embeds each question, retrieves chunks from a sharded and replicated Qdrant
cluster, asks an LLM for a grounded answer with citations, and abstains when the policies do not
contain the answer. Every stateless service runs as replicas behind Docker DNS, with a
replica-aware client that load balances and fails over. Prometheus, Grafana and Loki provide
metrics, dashboards, alerts and centralized logs.

## 2. Architecture

The system architecture diagram is provided in [docs/architecture.md](architecture.md). It shows the independent offline ingestion and online query pipelines, the shared Qdrant cluster, replicated stateless services, and the Prometheus/Grafana/Loki observability stack.

Key decisions:

1. **Separate ingestion and query services.** A long ingestion does not affect answer latency. The
   two pipelines scale separately.
2. **Qdrant cluster with 3 shards and replication factor 2.** One node can fail and the collection
   still answers. Clients try nodes in order.
3. **CPU embedding model (BAAI/bge-small-en-v1.5, 384 dimensions).** Small enough for CPU replicas
   on a laptop; the same model and tokenizer are used for indexing and querying.
4. **Two abstention gates.** A similarity threshold (`SCORE_THRESHOLD`) rejects queries with no
   relevant context before any LLM call. The prompt makes the model reply `INSUFFICIENT_CONTEXT`
   when the excerpts do not answer the question.
5. **Failure classification in ingestion.** A broken PDF is recorded as `failed` and not retried
   until it changes. A dependency outage is `deferred` and retried, so a cold start does not
   permanently mark documents as failed.
6. **Structured logs with request IDs.** Every query logs the request ID, hashed question, retrieved
   document IDs, top score, abstention reason and stage timings. Credentials are never logged.

## 3. Dataset and chunking

- Source: generated fictional coursework dataset. Four PDFs (motor, home, travel, and scope notes), eight pages total.
- Baseline ingestion indexed all four PDFs successfully (4 indexed, 0 duplicates, 0 failed); repeat scans skipped all four as duplicates. The 512-token/10% baseline collection is `insurance_policies`.
- Token counts use the embedding model's tokenizer.
- Evaluation set: 50 questions (15 simple, 10 complex or conditional, 10 cross-document, 5
  exclusions and limitations, 5 unanswerable, 5 irrelevant). The ten sample questions from the
  assignment are included. Structural checks pass for all 50 answers and cited source pages. Runtime mock evaluation is recorded below; manual semantic review and a real-LLM evaluation remain pending.

## 4. Abstention threshold calibration

All 50 questions were run against the mock LLM. `SCORE_THRESHOLD=0.58` yielded 6/10 correct abstentions (precision 1.00, recall 0.60), with 0 false abstentions among 40 answerable questions. Four related but unanswerable questions were still answered by the mock. Lower thresholds missed more irrelevant cases; raising the threshold enough to catch those related questions also rejected answerable questions. Keep the model-based abstention gate and calibrate it with a real LLM and a human-verified set. Results: `eval/results/mock-infra-threshold-058/summary.json`.
## 5. Parameter study (assignment 7.2)

All runs used the same 50 questions, synthetic corpus, mock LLM, and threshold 0.58. RAGAS was skipped because no external judge API key was configured. These are retrieval/latency observations, not answer-quality scores.

| Config | Chunk / overlap / top-k | Successful / 50 | Abstention precision | Abstention recall | P95 latency (s) | RAGAS |
|---|---|---:|---:|---:|---:|---|
| chunk256_o10_k5 | 256 / 10% / 5 | 50 | 1.00 | 0.50 | 0.458 | Not scored (mock) |
| chunk512_o10_k5 (baseline) | 512 / 10% / 5 | 50 | 1.00 | 0.60 | 0.488 | Not scored (mock) |
| chunk1024_o10_k5 | 1,024 / 10% / 5 | 50 | 1.00 | 0.60 | 0.432 | Not scored (mock) |
| chunk512_o0_k5 | 512 / 0% / 5 | 50 | 1.00 | 0.60 | 0.431 | Not scored (mock) |
| chunk512_o20_k5 | 512 / 20% / 5 | 50 | 1.00 | 0.60 | 0.443 | Not scored (mock) |
| chunk512_o10_k3 | 512 / 10% / 3 | 50 | 1.00 | 0.60 | 0.431 | Not scored (mock) |
| chunk512_o10_k10 | 512 / 10% / 10 | 50 | 1.00 | 0.60 | 0.482 | Not scored (mock) |

P95 differed by about 10 ms between top-k 3 and 10 in this run; generation latency dominated. The 1,024-token chunks were slightly faster, but the mock cannot establish a quality advantage. Per-run results are in `eval/results/<run>/`; overview: `eval/results/latency_vs_abstention.png` and `eval/results/experiment_summary.csv`.
## 6. Load testing and scalability (assignment 8)

A final cache-free run on the verified 3-node Qdrant cluster completed 1- and 2-replica scenarios at 1, 10, 25, 50 and 100 users, and 4-replica scenarios through 25 users. Each completed run lasted 10 seconds; the sweep was stopped to meet the submission deadline. This is a short infrastructure smoke benchmark, not the assignment's full 120-second test. All completed scenarios reported zero HTTP failures. Raw Locust CSV and container snapshots are under `loadtest/results/cluster-cache-free-short-20261210-232537/`. Earlier benchmark figures are omitted because they predated the clustered Qdrant verification.
## 7. Reliability and fault tolerance (assignment 9)

Run with `scripts/fault_injection.sh`. Expected behaviour is taken from the assignment.

| Failure scenario | Expected behaviour | Observed |
|---|---|---|
| Embedding replica fails | Requests go to the remaining replica | Passed: one replica stopped; remaining replica served query |
| Qdrant node fails | Retrieval continues through the other nodes (replication factor 2) | Passed: stopped node 1; query returned four citations; node restarted |
| LLM API unavailable | Bounded retries, then a graceful 503 response | Passed: mock provider stopped; gateway returned HTTP 503 in about 18 s |
| Invalid document uploaded | Failure logged, ingestion keeps running | Not tested in this run |
| Duplicate document uploaded | Not indexed twice | Passed: repeat ingestion skipped all four documents |
| High concurrent load | Load balancing or controlled backpressure | Completed short scenarios reported zero HTTP failures; see load-test artifacts |
| Relevant context unavailable | Abstain rather than generate an unsupported answer | Partially passed: 6/10 unanswerable and irrelevant questions abstained; 4 false negatives |

## 8. Monitoring and alerting

- Dashboards: request throughput, end-to-end latency P50/P95/P99, stage latency, error rate,
  abstentions by reason, replica failovers, token usage and estimated cost, ingestion throughput,
  Qdrant vector count and latency, CPU and memory per service, and error logs from Loki.
  Grafana and Prometheus were started locally; no dashboard screenshot was captured.
- Alerts (Prometheus rules): high P95 latency (over 5 s for 5 minutes), high 5xx ratio (over 5% for
  5 minutes), service unavailable (scrape target down for 1 minute), LLM provider errors rising.
  Alert rules are configured; an alert firing was not captured.
- Logs: JSON lines with timestamp, service, request ID and processing times, shown in Grafana
  Explore (Loki data source).

## 9. Verification performed for this submission

| Check | Result in this workspace |
|---|---|
| Generate synthetic corpus | Passed: four fictional PDFs, two pages each (eight pages total). |
| Strict dataset validator | Passed: required category counts, 50/50 answers, 50/50 questions with page citations, and source page bounds. |
| Chunker, PDF parser, and manifest focused tests | Passed: 16 tests. |
| Python compile check | Passed for `app`, `eval`, and `scripts`. |
| Docker Compose configuration syntax | Passed with a temporary validation password. |
| Full suite / Qdrant and gateway tests | Not verified: Windows Application Control blocked the native `grpc` extension during test collection. |
| Docker image build, live API query, parameter study, short load sweep, Qdrant failover, LLM outage handling, duplicate scan | Passed; see measurements above. RAGAS and real-provider quality were not run because no judge/provider key was configured. |
| Public API/Grafana URL | Not deployed. |

The validator confirms each citation points to an existing PDF page; it does not prove semantic correctness. Waqar should review the policy wording and answers before submission.

## 10. Limitations

- Similarity thresholds do not separate "related but unanswered" questions from answerable ones.
  The model gate is the main defence, and it depends on the LLM used.
- Tokens are counted with the embedding model's tokenizer; the LLM's own token count may differ
  slightly, which affects the cost estimate.
- The Qdrant cluster runs on one host in this design. Node failure is tolerated, host failure is not.
- Local (on-disk) Qdrant mode supports one process at a time; use the Compose cluster for concurrency.
- The answer key is synthetic and machine-checked for source/page integrity; the student should review the answers for semantic accuracy before grading.

## 11. Improvements

- Cross-encoder reranking after retrieval, and a hybrid dense plus sparse index.
- Calibrate the abstention threshold on the verified evaluation set; consider a learned classifier.
- Asynchronous ingestion through a queue (RabbitMQ or Kafka) for large uploads.
- Kubernetes with horizontal pod autoscaling for the stateless services.
- OpenTelemetry tracing to Tempo for per-request spans across services.
- A CI job that runs the unit tests and a RAG regression check on every change.

## 12. Declaration of AI assistance

AI assistance was used to construct the application updates, fictional policy corpus, and reference-answer drafts. The local validator checked reference counts and that cited PDF files/pages exist; the focused PDF/chunker tests passed. Waqar Ali should review all synthetic terms and answers. Runtime ingestion, retrieval latency, abstention, and short-load results are recorded above. No semantic quality scores or real-provider costs are claimed.




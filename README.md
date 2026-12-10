# Scalable RAG System with RAGOps (Assignment 03)

An insurance policy question-answering system built as two independently deployable pipelines
(offline ingestion and online query), sharing a sharded and replicated Qdrant cluster. This
submission uses a generated, fictional insurance corpus with 50 cited evaluation references.
It includes Docker Compose, monitoring, centralized logging, load tests, and evaluation tooling.

- Architecture and design decisions: [docs/architecture.md](docs/architecture.md)
- Technical report draft (fill in measured results): [docs/technical_report.md](docs/technical_report.md)
- Interactive API docs (after start): http://localhost:8080/docs

---

## 1. What is in this project

```
rag-ragops/
├── app/                     Python application (one codebase, several services)
│   ├── core/                config, logging, metrics, replica-aware HTTP client, embeddings,
│   │                        Qdrant access, LLM client, prompts, answer cache
│   ├── ingestion/           PDF parsing, token-aware chunking, manifest, pipeline, worker
│   └── services/            gateway, embedding, retrieval, generation, mock LLM (FastAPI)
├── docker/Dockerfile        one image for every Python service (CPU-only PyTorch)
├── docker-compose.yml       the full stack: 3 Qdrant nodes, Redis, replicated services,
│                            nginx, Prometheus, Grafana, Loki, Promtail, cAdvisor
├── deploy/                  nginx, Prometheus (+ alert rules), Grafana (+ dashboard), Loki, Promtail
├── eval/                    50-question evaluation set, validator, RAGAS evaluation runner
├── loadtest/                Locust scenarios, scenario runner, result plots
├── scripts/                 stack readiness, parameter experiments, fault injection,
│                            local (no-Docker) launcher, synthetic sample generator
├── tests/                   unit, integration and end-to-end tests (pytest)
├── data/raw/                optional instructor-provided PDFs (not used by default)
├── data/sample/             generated synthetic assignment corpus (4 PDFs)
└── docs/                    architecture and technical report
```

### Requirement coverage

| Assignment section | Where it is met |
|---|---|
| 3. Two pipelines, shared Qdrant | `app/ingestion/`, `app/services/gateway.py`, `docker-compose.yml` |
| 3.1 Offline: parse, chunk, embed, index, dedupe, log failures | `pdf_parser.py`, `chunker.py`, `manifest.py`, `pipeline.py` |
| 3.2 Online: embed, retrieve, prompt, LLM, cited answer, abstain, stats | `services/gateway.py`, `core/generation.py`, `core/prompts.py` |
| 4 Dataset and evaluation queries | `data/sample/` (generated synthetic corpus), `eval/questions.json` (50 questions with references) |
| 5 Containerization and scaling | `docker-compose.yml` (replicas, Qdrant shards and replicas) |
| 5.1 Demonstrations | `loadtest/run_scenarios.sh`, `scripts/fault_injection.sh`, `docker-compose.yml` |
| 6 Monitoring and logs | `deploy/prometheus`, `deploy/grafana`, `deploy/loki`, `deploy/promtail`, `core/metrics.py` |
| 6.1 Structured logs and 3+ alerts | `core/logging_utils.py`, `deploy/prometheus/alerts.yml` (4 alerts) |
| 7 RAGAS evaluation, 50 questions, abstention | `eval/run_eval.py`, `eval/questions.json`, `eval/validate_dataset.py` |
| 7.2 Parameter study | `scripts/run_experiments.sh` (chunk size, overlap, top-k) |
| 8 Load testing, 1/2/4 replicas, five workloads | `loadtest/locustfile.py`, `loadtest/run_scenarios.sh`, `loadtest/plot_results.py` |
| 9 Reliability | `scripts/fault_injection.sh`, `tests/test_gateway_and_replicas.py`, `tests/test_pipeline_resilience.py` |
| 11 Bonus | Implemented: Redis answer cache (`core/cache.py`), document versioning (`ingestion/pipeline.py`). Not implemented: reranking, hybrid search, RabbitMQ or Kafka, Kubernetes, OpenTelemetry, CI/CD |

**Dataset notice:** this project uses generated fictional teaching policies because the assignment asks for a generated dataset. They are not UBL policy wordings and do not represent real insurance terms. Infrastructure evaluation and partial load measurements are recorded in the technical report. They use a deterministic mock LLM, and no public live URL is deployed.

---

## 2. Prerequisites

| Tool | Why | Check |
|---|---|---|
| Docker Desktop (Windows, macOS) or Docker Engine (Linux), 6 GB+ RAM given to Docker | Runs the full stack | `docker version` |
| Python 3.13 (3.11+ also works) | Host tools: tests, load tests, evaluation | `python --version` |
| VS Code with the Python and Docker extensions | Editing and running from the integrated terminal | |
| Git Bash or WSL (Windows only) | Runs the `.sh` scripts | `bash --version` |
| An LLM API key (optional for the first run) | Real answers. Without it the bundled mock is used, and its answers are placeholders | |

---

## 3. First-time setup in VS Code

1. Unzip the project and open the folder in VS Code (`File > Open Folder`).
2. Open the integrated terminal (`Ctrl+`` ` or `Terminal > New Terminal`).
   On Windows, choose **Git Bash** from the terminal dropdown so the `.sh` scripts run.
3. Create your settings file and set your values:
   ```bash
   cp .env.example .env
   ```
   Edit `.env` in VS Code. Set `GRAFANA_ADMIN_PASSWORD`. For real answers, set `LLM_BASE_URL`,
   `LLM_API_KEY` and `LLM_MODEL` (examples are in the file). **Never commit `.env`.**
4. The generated synthetic corpus is already in `data/sample/` and is mounted by default. To
   regenerate its PDFs, run `python scripts/make_sample_corpus.py data/sample`.
5. Create a host virtual environment for tests and tools:
   ```bash
   python -m venv .venv
   source .venv/bin/activate          # Windows Git Bash: source .venv/Scripts/activate
   # Install the CPU-only PyTorch first (the default wheel pulls in gigabytes of CUDA libraries):
   pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
   pip install -r requirements-dev.txt
   ```
   VS Code will offer to use `.venv` as the interpreter. Accept.

---

## 4. Run the full system with Docker (recommended)

From the VS Code terminal in the project folder:

```bash
docker compose up --build -d
```

The first build takes several minutes (CPU PyTorch is about 200 MB). The first start also downloads
the embedding model (about 130 MB) into the `hf-cache` volume. Check progress and wait until ready:

```bash
docker compose ps                    # every service should be "running" or "healthy"
scripts/wait_for_stack.sh 600        # returns 0 when the gateway reports ready
```

Open these in your browser:

| What | URL | Login |
|---|---|---|
| Public API (through nginx) and interactive docs | http://localhost:8080/docs | none |
| Grafana dashboards (RAG overview, logs) | http://localhost:3000 | `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD` |
| Prometheus targets and alerts | http://localhost:9090 | none |
| Qdrant dashboard (node 1) | http://localhost:6333/dashboard | none |

Ask a question:

```bash
curl -s -X POST http://localhost:8080/query \
  -H 'Content-Type: application/json' \
  -d '{"question": "What risks are covered under the motor insurance policy?"}'
```

The response contains `answer`, `abstained`, `citations` (document, pages, section, score) and
`timings_ms`. An unrelated question such as `What is the price of Bitcoin today?` returns
`abstained: true`.

Scale a stateless service (example: four gateway replicas):

```bash
docker compose up -d --scale gateway=4
```

Stop everything (data is kept in volumes):

```bash
docker compose down
```

### Using a real LLM

For the free-tier Gemini setup, create an API key in [Google AI Studio](https://aistudio.google.com/app/apikey), then edit your private `.env`: set `LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`, `LLM_MODEL=gemini-3.5-flash-lite`, and `LLM_API_KEY` to your key. Restart the generation and gateway services:

```bash
docker compose up -d generation gateway
```

Set `LLM_PRICE_IN_PER_MTOK` and `LLM_PRICE_OUT_PER_MTOK` from your provider's price list so the
cost panel is meaningful. Free tiers have rate limits: the load-test document records them.

---

## 5. Run without Docker (for a quick local check)

This runs every service as a plain process, with an on-disk Qdrant. It has no Qdrant cluster and
no monitoring, so use it for development and checks only.

```bash
scripts/run_local.sh
```

That starts the mock LLM, the embedding service, ingests `data/sample` (or `INCOMING_DIR`), then starts
retrieval, generation and the gateway on port 8000. Stop with `scripts/stop_local.sh`. To use the
synthetic samples:

```bash
INCOMING_DIR=$PWD/data/sample scripts/run_local.sh
```

Windows PowerShell users without Git Bash can run the same steps manually: start each service with
`python -m uvicorn app.services.<name>:app --port <port>` (ports 8001 embedding, 8002 retrieval,
8003 generation, 8000 gateway, 8004 mock LLM), with the environment variables set in
`scripts/run_local.sh`.

---

## 6. Run and check the tests (VS Code)

With the `.venv` active:

```bash
pytest -q
```

Or use the VS Code **Testing** panel (pytest is enabled in `.vscode/settings.json`).

The suite includes the following tests; run them where dependencies and services are available:

| File | What it checks |
|---|---|
| `test_chunker.py` | Chunk budget, overlap, page and section tracking, heading detection |
| `test_pdf_and_manifest.py` | PDF parsing, rejection of non-PDF and empty files, atomic claims, versioning |
| `test_pipeline_resilience.py` | Outages are deferred and retried; broken files are recorded and not retried |
| `test_gateway_and_replicas.py` | Cited answers, abstention reasons, graceful 503, request IDs, replica failover |
| `test_vector_store.py` | Upsert, search, delete by document, unreachable-node handling |
| `test_end_to_end.py` | Real embedding model, real PDFs, real chunking, cited and abstained answers, idempotent re-ingestion |

---

## 7. Evaluation (RAGAS and abstention)

1. Check the synthetic dataset, category counts, references, and source pages against the minimums:
   ```bash
   python eval/validate_dataset.py
   ```
   It verifies category counts, all reference answers, and that each cited source PDF page exists. The authored answer key is `eval/reference_answers.json`.

2. Run the evaluation against the running gateway:
   ```bash
   python eval/run_eval.py --run-name baseline
   ```
   Results go to `eval/results/baseline/` (`summary.json`, `per_question.csv`).

3. RAGAS needs a judge LLM. Use the Gemini endpoint and model above (the same key is fine) and set these in `.env` or your shell:
   ```bash
   export EVAL_JUDGE_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
   export EVAL_JUDGE_API_KEY=your_private_gemini_api_key
   export EVAL_JUDGE_MODEL=gemini-3.5-flash-lite
   ```
   Do not use the mock LLM as the judge. The runner refuses to do so.

4. Parameter study (chunk size, overlap, top-k):
   ```bash
   scripts/run_experiments.sh
   ```
   Then plot the comparison figures (900 dpi):
   ```bash
   python loadtest/plot_results.py --experiments eval/results
   ```

---

## 8. Load tests and fault injection

Install the host tools first (`pip install -r requirements-dev.txt`). Use a stack without the
answer cache for the throughput numbers, so repeated questions are not served from Redis. Set
`REDIS_URL=` (empty) in `.env` and run `docker compose up -d`.

Load test at 1, 2 and 4 replicas, with 1, 10, 25, 50 and 100 concurrent users:

```bash
loadtest/run_scenarios.sh "1 2 4" 120s
python loadtest/plot_results.py loadtest/results/<timestamp>
```

The runner saves Locust CSVs and a `docker stats` snapshot per run. The plots show throughput,
P95 latency and failure rate against users, one line per replica count. Use the mock LLM for
infrastructure numbers and report them separately from real end-to-end RAG numbers, as the
assignment requires.

Reliability tests (run while the stack is up):

```bash
scripts/fault_injection.sh
```

This stops an embedding replica, a Qdrant node and the LLM service in turn, drops an invalid and a
duplicate PDF into `data/sample`, and sends an out-of-scope question. Results are written to
`loadtest/results/fault_<timestamp>.md`. Expected behaviour is in the table in
`docs/technical_report.md`.

---

## 9. What you must do before submitting

### 9.1 Generate and ingest the synthetic dataset
The four fictional PDFs are checked into `data/sample/`. Regenerate them with `python scripts/make_sample_corpus.py data/sample`; Compose ingests that folder by default. Check the log with `docker compose logs -f ingestion-worker`. The corpus is explicitly synthetic, not UBL data.

### 9.2 Verify evaluation references
Run `python eval/validate_dataset.py --strict`. The answer key and source pages are authored alongside the generated policy content; inspect `eval/reference_answers.json` and the cited PDF pages before submission.

### 9.3 Review recorded measurements
The evaluation, threshold calibration, parameter study, and available cache-free load results are recorded in `docs/technical_report.md`. They use a deterministic mock LLM; RAGAS and real-provider answer quality were not evaluated. See the report for the partial load sweep and remaining limitations.
### 9.4 Deploy the live URL
The assignment asks for a live Grafana and API URL. Run the same `docker compose up -d` on a
virtual machine with a public address (for example a cloud VM with ports 8080 and 3000 open), or
expose your laptop with a tunnel for the demonstration. Keep the admin password in `.env` on that
machine and do not share it.

### 9.5 Build the submission zip
```bash
# from the parent folder
zip -r rag-ragops-submission.zip rag-ragops -x "*/.venv/*" "*/__pycache__/*" "*/logs/*" "*/.env" "*/data/raw/*.pdf"
```
Include the GitHub repository URL, the live URL, the dashboard screenshots and the technical report.

---

## 10. Troubleshooting

| Symptom | Fix |
|---|---|
| `port is already allocated` | Another program uses 8080, 3000, 9090, 6333 or 8000. Stop it or change the host port in `docker-compose.yml`. |
| Containers restart in a loop, memory errors | Give Docker at least 6 GB (Docker Desktop, Settings, Resources). |
| `qdrant-node-2` or `-3` keeps restarting | Run `docker compose logs qdrant-node-2`. The bootstrap node must be up first; `docker compose up -d qdrant-node-1` then the rest. |
| Retrieval returns 503 | Check `docker compose ps` and `docker compose logs retrieval`. The collection may not exist yet: the ingestion worker creates it at start. |
| Every answer abstains | Lower `SCORE_THRESHOLD` after checking the scores in `eval/results/*/per_question.csv`, or confirm the documents were indexed (`docker compose logs ingestion-worker`). |
| Document listed as `failed` | Read the error in the ingestion log. Scanned PDFs (no text layer) need OCR first. Fix or replace the file; it is retried when its content changes. |
| First queries are slow after a restart | Wait for `scripts/wait_for_stack.sh` to pass before testing, then send one warm-up question. |
| `scripts/*.sh: Permission denied` on Windows | Run them from Git Bash (`bash scripts/wait_for_stack.sh`). |
| Locust not found | Activate `.venv` and run `pip install -r requirements-dev.txt`. |

---

## 11. Security notes

- Keys are read from environment variables and never written to logs or images. `.env` is in
  `.gitignore` and `.dockerignore`.
- Internal services are not published to the host; only nginx (8080), Grafana (3000),
  Prometheus (9090), Qdrant node 1 (6333, for the dashboard; remove this mapping in production)
  and Loki (3100) are.
- Inputs are validated: question length, top-k bounds and vector dimensions. Prompts instruct the
  model to treat retrieved text as data.
- Containers run as a non-root user.



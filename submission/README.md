# RAGOps Assignment Submission

**Student:** Waqar Ali (BSDSF23A027)  
**GitHub:** https://github.com/waqi786/rag-ragops  
**Project:** Scalable RAG system for synthetic insurance policy QA

## Contents

- `docs/technical_report.md` — architecture, dataset, 50-question evaluation, threshold calibration, parameter study, load results, reliability checks and limitations.
- `docs/architecture.md` — system architecture diagram and service description.
- `eval/questions.json`, `eval/reference_answers.json` — 50 evaluation questions, answer references and citation pages.
- `eval/results/` — threshold evaluation and seven parameter-study runs, including per-question CSVs and summaries.
- `data/sample/` — four generated fictional policy PDFs used by the RAG system.
- `loadtest/results/cache-free-cluster/` — raw Locust CSVs and container snapshots for completed 1/2 replica scenarios (1, 10, 25, 50, 100 users) and completed 4 replica scenarios (1, 10, 25 users).

Application source, Docker Compose deployment, dashboards, and tests are in the GitHub repository above.

## Verification and limitations

The 50-question dataset passed strict structural validation. Runtime evaluation and parameter runs used the deterministic mock LLM; they are infrastructure and retrieval observations, not semantic answer-quality scores. RAGAS was not run because no judge API key was configured. The final cache-free load sweep is intentionally partial: each completed scenario lasted 10 seconds; 4 replicas at 50 and 100 users were not completed. One Qdrant-node failure, mock-provider outage handling, and duplicate-ingestion behavior were verified. Invalid-PDF fault injection was not completed.

No public API/Grafana URL or dashboard screenshots are included because deployment was local only. Local endpoints when the stack is running: API `http://localhost:8080/docs`; Grafana `http://localhost:3000`. The included policies are synthetic coursework examples, not real UBL insurance documents.

## Reproduce

From the repository root, copy `.env.example` to `.env`, set the required local configuration, then run `docker compose up -d --build`. See the repository README for setup and evaluation commands. Do not submit `.env` or credentials.

"""Runs the evaluation set through the running gateway and reports:

  * abstention precision and recall (unanswerable and irrelevant questions should abstain)
  * client-side latency P50 / P95 / P99 and server-side stage timings
  * RAGAS metrics: faithfulness, answer relevancy, context precision, context recall,
    answer correctness (only for questions that have a verified reference answer)

RAGAS needs a judge LLM. Set EVAL_JUDGE_BASE_URL, EVAL_JUDGE_API_KEY and EVAL_JUDGE_MODEL.
Do not use the mock LLM as the judge: its answers are placeholders, so the scores would be meaningless.

Examples:
  python eval/run_eval.py --run-name baseline
  python eval/run_eval.py --run-name chunk256 --collection policies_c256_o10 --top-k 5
  python eval/run_eval.py --run-name retrieval_only --skip-ragas
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import statistics
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = ROOT / "eval" / "questions.json"
RESULTS = ROOT / "eval" / "results"
SHOULD_ABSTAIN = {"unanswerable", "irrelevant"}


def _nan_to_none(value):
    """json.dumps writes NaN, which is not valid JSON. Use null instead."""
    if isinstance(value, float) and value != value:
        return None
    if isinstance(value, dict):
        return {k: _nan_to_none(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_nan_to_none(v) for v in value]
    return value


def percentile(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    ordered = sorted(values)
    k = (len(ordered) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def query_gateway(client: httpx.Client, question: dict, args) -> dict:
    body = {"question": question["question"], "include_contexts": True}
    if args.collection:
        body["collection"] = args.collection
    if args.top_k:
        body["top_k"] = args.top_k
    started = time.perf_counter()
    try:
        response = client.post(f"{args.gateway}/query", json=body, timeout=180)
        elapsed = time.perf_counter() - started
    except httpx.HTTPError as exc:
        return {"status": "error", "error": type(exc).__name__, "client_latency_s": None}
    if response.status_code != 200:
        return {"status": f"http_{response.status_code}", "client_latency_s": elapsed}
    data = response.json()
    data["status"] = "ok"
    data["client_latency_s"] = elapsed
    return data


def ragas_scores(rows: list[dict], judge_model: str, base_url: str, api_key: str) -> dict[str, dict]:
    """Returns {question_id: {metric: score}} for rows with references."""
    from openai import AsyncOpenAI
    from ragas.embeddings.base import BaseRagasEmbedding
    from ragas.llms import llm_factory
    from ragas.metrics.collections import (
        AnswerCorrectness,
        AnswerRelevancy,
        ContextPrecisionWithReference,
        ContextRecall,
        Faithfulness,
    )
    from sentence_transformers import SentenceTransformer

    class LocalEmbeddings(BaseRagasEmbedding):
        def __init__(self):
            super().__init__()
            self._model = SentenceTransformer("BAAI/bge-small-en-v1.5", device="cpu")

        def embed_text(self, text, **kwargs):
            return self._model.encode(text, normalize_embeddings=True).tolist()

        async def aembed_text(self, text, **kwargs):
            return self.embed_text(text)

    llm = llm_factory(judge_model, provider="openai", client=AsyncOpenAI(base_url=base_url, api_key=api_key))
    embeddings = LocalEmbeddings()
    metrics = {
        "faithfulness": Faithfulness(llm=llm),
        "answer_relevancy": AnswerRelevancy(llm=llm, embeddings=embeddings),
        "context_precision": ContextPrecisionWithReference(llm=llm),
        "context_recall": ContextRecall(llm=llm),
        "answer_correctness": AnswerCorrectness(llm=llm, embeddings=embeddings),
    }

    async def score_all() -> dict[str, dict]:
        out: dict[str, dict] = {}
        for row in rows:
            contexts = [c["text"] for c in row["contexts"] or []]
            scores: dict[str, float | None] = {}
            for name, metric in metrics.items():
                try:
                    if name == "faithfulness":
                        result = await metric.ascore(user_input=row["question"], response=row["answer"], retrieved_contexts=contexts)
                    elif name == "answer_relevancy":
                        result = await metric.ascore(user_input=row["question"], response=row["answer"])
                    elif name == "context_precision":
                        result = await metric.ascore(user_input=row["question"], reference=row["reference"], retrieved_contexts=contexts)
                    elif name == "context_recall":
                        result = await metric.ascore(user_input=row["question"], retrieved_contexts=contexts, reference=row["reference"])
                    else:
                        result = await metric.ascore(user_input=row["question"], response=row["answer"], reference=row["reference"])
                    scores[name] = float(result.value)
                except Exception as exc:  # one failed judgement should not sink the run
                    scores[name] = None
                    print(f"  ragas {name} failed for {row['id']}: {type(exc).__name__}", file=sys.stderr)
            out[row["id"]] = scores
        return out

    return asyncio.run(score_all())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gateway", default=os.getenv("GATEWAY_URL", "http://localhost:8080"))
    parser.add_argument("--run-name", required=True)
    parser.add_argument("--collection")
    parser.add_argument("--top-k", type=int)
    parser.add_argument("--limit", type=int, help="only the first N questions (smoke runs)")
    parser.add_argument("--skip-ragas", action="store_true")
    parser.add_argument("--allow-mock-judge", action="store_true")
    args = parser.parse_args()

    data = json.loads(QUESTIONS.read_text())
    questions = data["questions"][: args.limit] if args.limit else data["questions"]
    out_dir = RESULTS / args.run_name
    out_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    with httpx.Client() as client:
        for q in questions:
            result = query_gateway(client, q, args)
            ok = result["status"] == "ok"
            timings = result.get("timings_ms", {}) if ok else {}
            rows.append({
                "id": q["id"],
                "category": q["category"],
                "question": q["question"],
                "expected": q["expected"],
                "status": result["status"],
                "answer": result.get("answer", ""),
                "abstained": bool(result.get("abstained")) if ok else None,
                "abstain_reason": result.get("abstain_reason") if ok else None,
                "citations": json.dumps(result.get("citations", [])) if ok else "[]",
                "contexts": result.get("contexts") if ok else [],
                "reference": q.get("reference_answer"),
                "client_latency_s": result["client_latency_s"],
                "embed_ms": timings.get("embed_ms"),
                "retrieve_ms": timings.get("retrieve_ms"),
                "generate_ms": timings.get("generate_ms"),
            })
            print(f"{q['id']} {q['category']:<22} status={result['status']} abstained={rows[-1]['abstained']}")

    # Abstention confusion counts.
    tp = fp = tn = fn = 0
    for r in rows:
        if r["status"] != "ok":
            continue
        should = r["category"] in SHOULD_ABSTAIN
        if should and r["abstained"]:
            tp += 1
        elif should and not r["abstained"]:
            fn += 1
        elif not should and r["abstained"]:
            fp += 1
        else:
            tn += 1
    precision = tp / (tp + fp) if tp + fp else float("nan")
    recall = tp / (tp + fn) if tp + fn else float("nan")

    ok_latencies = [r["client_latency_s"] for r in rows if r["status"] == "ok"]
    summary: dict = {
        "run_name": args.run_name,
        "collection": args.collection or "(default)",
        "top_k": args.top_k or "(default)",
        "questions": len(rows),
        "successful_responses": len(ok_latencies),
        "failed_responses": len(rows) - len(ok_latencies),
        "abstention": {"precision": precision, "recall": recall, "tp": tp, "fp": fp, "tn": tn, "fn": fn},
        "latency_s": {
            "p50": percentile(ok_latencies, 0.50),
            "p95": percentile(ok_latencies, 0.95),
            "p99": percentile(ok_latencies, 0.99),
            "mean": statistics.fmean(ok_latencies) if ok_latencies else float("nan"),
        },
        "server_stage_mean_ms": {
            stage: statistics.fmean([r[stage] for r in rows if r.get(stage) is not None] or [float("nan")])
            for stage in ("embed_ms", "retrieve_ms", "generate_ms")
        },
        "ragas": {},
    }

    judge_url = os.getenv("EVAL_JUDGE_BASE_URL")
    judge_key = os.getenv("EVAL_JUDGE_API_KEY", "")
    judge_model = os.getenv("EVAL_JUDGE_MODEL", "")
    scorable = [r for r in rows if r["reference"] and r["status"] == "ok" and not r["abstained"]]
    if args.skip_ragas:
        summary["ragas"] = {"status": "skipped (--skip-ragas)"}
    elif not (judge_url and judge_model):
        summary["ragas"] = {"status": "skipped: set EVAL_JUDGE_BASE_URL, EVAL_JUDGE_API_KEY and EVAL_JUDGE_MODEL"}
    elif "mock" in judge_url and not args.allow_mock_judge:
        summary["ragas"] = {"status": "refused: the mock LLM cannot judge answers"}
    elif not scorable:
        summary["ragas"] = {"status": "no questions with verified references were answered"}
    else:
        per_q = ragas_scores(scorable, judge_model, judge_url, judge_key)
        names = ["faithfulness", "answer_relevancy", "context_precision", "context_recall", "answer_correctness"]
        means = {}
        for name in names:
            vals = [per_q[q][name] for q in per_q if per_q[q].get(name) is not None]
            means[name] = statistics.fmean(vals) if vals else None
        summary["ragas"] = {"status": "ok", "scored_questions": len(scorable), "means": means}
        for r in rows:
            if r["id"] in per_q:
                r.update({f"ragas_{k}": v for k, v in per_q[r["id"]].items()})

    (out_dir / "summary.json").write_text(json.dumps(_nan_to_none(summary), indent=2, default=str))
    fields = [k for k in rows[0].keys() if k not in ("contexts",)] if rows else []
    for r in rows:
        r.pop("contexts", None)
    extra = sorted({k for r in rows for k in r if k not in fields and k != "contexts"})
    with (out_dir / "per_question.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields + extra)
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(_nan_to_none({k: summary[k] for k in ("abstention", "latency_s", "ragas")}), indent=2, default=str))
    print(f"results written to {out_dir.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

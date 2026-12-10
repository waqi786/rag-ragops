"""Prometheus metric definitions shared by every service."""

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from starlette.responses import Response

LATENCY_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 1.5, 2, 3, 5, 8, 13, 21, 30, 60)

HTTP_REQUESTS = Counter(
    "rag_http_requests_total",
    "HTTP requests by service, endpoint and status code.",
    ["service", "endpoint", "status"],
)
REQUEST_LATENCY = Histogram(
    "rag_request_latency_seconds",
    "End-to-end HTTP latency by service and endpoint.",
    ["service", "endpoint"],
    buckets=LATENCY_BUCKETS,
)
STAGE_LATENCY = Histogram(
    "rag_stage_latency_seconds",
    "Latency of each pipeline stage (embed, retrieve, generate, ingest_document).",
    ["stage"],
    buckets=LATENCY_BUCKETS,
)
ABSTENTIONS = Counter(
    "rag_abstentions_total",
    "Queries answered with an abstention, by reason.",
    ["reason"],
)
RETRIEVED_CHUNKS = Histogram(
    "rag_retrieved_chunks",
    "Number of chunks returned by Qdrant per query.",
    buckets=(0, 1, 3, 5, 10, 20),
)
LLM_TOKENS = Counter("rag_llm_tokens_total", "LLM tokens by direction.", ["direction"])
LLM_COST_USD = Counter("rag_llm_cost_usd_total", "Estimated LLM spend in USD.")
LLM_ERRORS = Counter("rag_llm_errors_total", "LLM call failures by reason.", ["reason"])
REPLICA_FAILOVERS = Counter(
    "rag_replica_failovers_total",
    "Requests that were re-sent to another replica after a failure.",
    ["target"],
)
INGEST_DOCUMENTS = Counter(
    "rag_ingest_documents_total",
    "Documents processed by the offline pipeline, by outcome.",
    ["status"],
)
INGEST_CHUNKS = Counter("rag_ingest_chunks_total", "Chunks indexed into Qdrant.")
INGEST_IN_PROGRESS = Gauge("rag_ingest_in_progress", "Documents currently being processed.")
CACHE_EVENTS = Counter("rag_cache_events_total", "Answer cache events.", ["result"])


def metrics_response() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

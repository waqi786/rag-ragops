"""Central configuration. Every setting comes from environment variables so the
same image runs unchanged in Docker Compose, on a laptop, or in tests."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


def _str(name: str, default: str) -> str:
    value = os.getenv(name)
    return default if value is None or value.strip() == "" else value.strip()


def _int(name: str, default: int) -> int:
    return int(_str(name, str(default)))


def _float(name: str, default: float) -> float:
    return float(_str(name, str(default)))


def _list(name: str, default: str) -> list[str]:
    return [item.strip() for item in _str(name, default).split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    # Identity and logging
    service_name: str
    log_level: str
    metrics_port: int

    # Embedding model (must be identical for indexing and querying)
    embedding_model: str
    embedding_dim: int
    embedding_query_prefix: str
    embedding_threads: int
    embedding_batch_size: int

    # Service addresses (Docker DNS names in Compose)
    embedding_url: str
    retrieval_url: str
    generation_url: str

    # Qdrant (comma-separated node URLs; the first reachable node is used)
    qdrant_urls: list[str]
    qdrant_api_key: str | None
    collection_name: str
    shard_number: int
    replication_factor: int

    # Offline pipeline
    incoming_dir: str
    manifest_db: str
    ingest_poll_s: float
    chunk_size_tokens: int
    chunk_overlap_pct: int
    retry_failed_documents: bool
    stale_claim_s: float

    # Online pipeline
    top_k: int
    max_top_k: int
    score_threshold: float
    max_question_chars: int
    redis_url: str | None
    cache_ttl_s: int

    # LLM provider (any OpenAI-compatible chat completions endpoint)
    llm_base_url: str
    llm_api_key: str | None
    llm_model: str
    llm_timeout_s: float
    llm_max_retries: int
    llm_price_in_per_mtok: float
    llm_price_out_per_mtok: float
    llm_max_output_tokens: int

    # Inter-service HTTP
    http_timeout_s: float
    http_max_retries: int

    # Mock LLM (infrastructure testing only)
    mock_llm_latency_ms: int
    mock_llm_error_rate: float


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        service_name=_str("SERVICE_NAME", "app"),
        log_level=_str("LOG_LEVEL", "INFO").upper(),
        metrics_port=_int("METRICS_PORT", 9100),
        embedding_model=_str("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"),
        embedding_dim=_int("EMBEDDING_DIM", 384),
        embedding_query_prefix=_str(
            "EMBEDDING_QUERY_PREFIX",
            "Represent this sentence for searching relevant passages: ",
        ),
        embedding_threads=_int("EMBEDDING_THREADS", 1),
        embedding_batch_size=_int("EMBEDDING_BATCH_SIZE", 32),
        embedding_url=_str("EMBEDDING_URL", "http://embedding:8000"),
        retrieval_url=_str("RETRIEVAL_URL", "http://retrieval:8000"),
        generation_url=_str("GENERATION_URL", "http://generation:8000"),
        qdrant_urls=_list("QDRANT_URLS", "http://qdrant-node-1:6333"),
        qdrant_api_key=os.getenv("QDRANT_API_KEY") or None,
        collection_name=_str("COLLECTION_NAME", "insurance_policies"),
        shard_number=_int("QDRANT_SHARD_NUMBER", 3),
        replication_factor=_int("QDRANT_REPLICATION_FACTOR", 2),
        incoming_dir=_str("INCOMING_DIR", "/data/incoming"),
        manifest_db=_str("MANIFEST_DB", "/data/state/manifest.db"),
        ingest_poll_s=_float("INGEST_POLL_S", 10.0),
        chunk_size_tokens=_int("CHUNK_SIZE_TOKENS", 512),
        chunk_overlap_pct=_int("CHUNK_OVERLAP_PCT", 10),
        retry_failed_documents=_str("RETRY_FAILED_DOCUMENTS", "false").lower() == "true",
        stale_claim_s=_float("STALE_CLAIM_S", 900.0),
        top_k=_int("TOP_K", 5),
        max_top_k=_int("MAX_TOP_K", 10),
        score_threshold=_float("SCORE_THRESHOLD", 0.58),
        max_question_chars=_int("MAX_QUESTION_CHARS", 1000),
        redis_url=os.getenv("REDIS_URL") or None,
        cache_ttl_s=_int("CACHE_TTL_S", 3600),
        llm_base_url=_str("LLM_BASE_URL", "http://mock-llm:8000/v1"),
        llm_api_key=os.getenv("LLM_API_KEY") or None,
        llm_model=_str("LLM_MODEL", "mock-model"),
        llm_timeout_s=_float("LLM_TIMEOUT_S", 5.0),
        llm_max_retries=_int("LLM_MAX_RETRIES", 1),
        llm_price_in_per_mtok=_float("LLM_PRICE_IN_PER_MTOK", 0.0),
        llm_price_out_per_mtok=_float("LLM_PRICE_OUT_PER_MTOK", 0.0),
        llm_max_output_tokens=_int("LLM_MAX_OUTPUT_TOKENS", 400),
        http_timeout_s=_float("HTTP_TIMEOUT_S", 20.0),
        http_max_retries=_int("HTTP_MAX_RETRIES", 2),
        mock_llm_latency_ms=_int("MOCK_LLM_LATENCY_MS", 300),
        mock_llm_error_rate=_float("MOCK_LLM_ERROR_RATE", 0.0),
    )

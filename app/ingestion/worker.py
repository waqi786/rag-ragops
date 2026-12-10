"""Offline ingestion worker.

Usage:
  python -m app.ingestion.worker            # run forever, poll INCOMING_DIR
  python -m app.ingestion.worker --once     # one scan, then exit (used by experiments)
  python -m app.ingestion.worker --collection NAME --chunk-size 256 --overlap-pct 10 --once

The worker talks to the embedding service over HTTP (so the model runs in one
place) and writes directly to Qdrant. Several workers can share the incoming
folder and the manifest volume: the manifest's atomic claims keep them from
indexing the same document twice."""

from __future__ import annotations

import argparse
import logging
import time
from pathlib import Path

from app.core.config import get_settings
from app.core.logging_utils import configure_logging, log_event
from app.core.replicas import ReplicaClient
from app.core.vector_store import VectorStore
from app.ingestion.chunker import TokenCounter
from app.ingestion.manifest import Manifest
from app.ingestion.pipeline import PipelineConfig, process_document

logger = logging.getLogger("ingestion.worker")


def make_token_counter(model_name: str) -> TokenCounter:
    """Count tokens with the same tokenizer the embedding model uses."""
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(model_name)

    def count(words: list[str]) -> list[int]:
        encoded = tokenizer(words, add_special_tokens=False)["input_ids"]
        return [max(1, len(ids)) for ids in encoded]

    return count


def make_embed_fn(client: ReplicaClient):
    def embed(texts: list[str]) -> list[list[float]]:
        response = client.request("POST", "/embed", json_body={"texts": texts, "input_type": "passage"})
        if response.status_code != 200:
            raise RuntimeError(f"embedding service HTTP {response.status_code}")
        return response.json()["vectors"]

    return embed


def ensure_collection_ready(store: VectorStore, name: str, dim: int, shards: int, replication: int) -> None:
    """Qdrant nodes may still be joining the cluster when the worker starts, so retry."""
    for attempt in range(30):
        try:
            store.ensure_collection(name, dim, shards, replication)
            return
        except Exception as exc:
            log_event(logger, logging.WARNING, "qdrant not ready, retrying",
                      attempt=attempt + 1, error=type(exc).__name__)
            time.sleep(min(10, 1 + attempt))
    raise RuntimeError("Qdrant collection could not be created")


def wait_for_embedding(client: ReplicaClient, timeout_s: float = 600.0) -> None:
    """Compose does not wait for `depends_on` readiness, and the first start downloads the model."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if client.health():
            log_event(logger, logging.INFO, "embedding service ready")
            return
        log_event(logger, logging.INFO, "waiting for embedding service")
        time.sleep(5)
    raise RuntimeError("embedding service did not become ready")


def scan_once(incoming: Path, cfg: PipelineConfig, manifest: Manifest, store, embed, counter) -> dict:
    summary = {"indexed": 0, "duplicate": 0, "failed": 0, "deferred": 0, "skipped": 0}
    if not incoming.exists():
        log_event(logger, logging.WARNING, "incoming directory missing", path=str(incoming))
        return summary
    for path in sorted(incoming.rglob("*.pdf")):
        if not path.is_file():
            continue
        outcome = process_document(path, cfg, manifest, store, embed, counter)
        summary[outcome] = summary.get(outcome, 0) + 1
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline ingestion worker")
    parser.add_argument("--once", action="store_true", help="scan once and exit")
    parser.add_argument("--collection")
    parser.add_argument("--chunk-size", type=int)
    parser.add_argument("--overlap-pct", type=int)
    parser.add_argument("--incoming-dir")
    args = parser.parse_args(argv)

    configure_logging()
    s = get_settings()
    collection = args.collection or s.collection_name
    cfg = PipelineConfig(
        collection=collection,
        dim=s.embedding_dim,
        chunk_size=args.chunk_size or s.chunk_size_tokens,
        overlap_pct=args.overlap_pct if args.overlap_pct is not None else s.chunk_overlap_pct,
        retry_failed=s.retry_failed_documents,
        stale_claim_s=s.stale_claim_s,
    )
    incoming = Path(args.incoming_dir or s.incoming_dir)

    store = VectorStore(s.qdrant_urls, api_key=s.qdrant_api_key)
    ensure_collection_ready(store, collection, s.embedding_dim, s.shard_number, s.replication_factor)
    manifest = Manifest(s.manifest_db)
    embedder = ReplicaClient(s.embedding_url, s.http_timeout_s * 3, s.http_max_retries)
    embed = make_embed_fn(embedder)
    counter = make_token_counter(s.embedding_model)
    wait_for_embedding(embedder)

    log_event(logger, logging.INFO, "ingestion started", collection=collection,
              chunk_size=cfg.chunk_size, overlap_pct=cfg.overlap_pct, incoming=str(incoming))

    if args.once:
        summary = scan_once(incoming, cfg, manifest, store, embed, counter)
        log_event(logger, logging.INFO, "scan complete", **summary)
        if summary["failed"]:
            return 1  # at least one document is broken: see the logs
        return 2 if summary["deferred"] else 0  # 2 = some documents need another run

    from prometheus_client import start_http_server

    start_http_server(s.metrics_port)
    while True:
        try:
            summary = scan_once(incoming, cfg, manifest, store, embed, counter)
            if summary["indexed"]:
                log_event(logger, logging.INFO, "scan complete", **summary)
        except Exception as exc:  # keep the loop alive whatever happens
            log_event(logger, logging.ERROR, "scan crashed, will retry", error=type(exc).__name__)
        time.sleep(s.ingest_poll_s)


if __name__ == "__main__":
    raise SystemExit(main())

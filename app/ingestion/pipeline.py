"""One document through the offline pipeline:
claim -> parse -> chunk -> embed -> upsert to Qdrant -> supersede old versions -> record.

Failures are recorded in the manifest with their error text and never stop the
worker. Re-running on the same file is a no-op because of the content hash."""

from __future__ import annotations

import hashlib
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.core.logging_utils import log_event
from app.core.metrics import INGEST_CHUNKS, INGEST_DOCUMENTS, INGEST_IN_PROGRESS, STAGE_LATENCY
from app.core.replicas import UpstreamUnavailable
from app.core.vector_store import QdrantUnavailable, VectorStore, point_id_for
from app.ingestion.chunker import TokenCounter, build_chunks
from app.ingestion.manifest import Manifest
from app.ingestion.pdf_parser import DocumentParseError, parse_pdf

logger = logging.getLogger(__name__)

EmbedFn = Callable[[list[str]], list[list[float]]]
UPSERT_BATCH = 256


@dataclass(frozen=True)
class PipelineConfig:
    collection: str
    dim: int
    chunk_size: int
    overlap_pct: int
    retry_failed: bool
    stale_claim_s: float
    embed_batch: int = 64


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def process_document(
    path: Path,
    cfg: PipelineConfig,
    manifest: Manifest,
    store: VectorStore,
    embed: EmbedFn,
    count_tokens: TokenCounter,
) -> str:
    """Returns the outcome: indexed, duplicate, failed, deferred, or skipped."""
    doc_hash = sha256_file(path)
    claim = manifest.claim(cfg.collection, doc_hash, str(path), cfg.retry_failed, cfg.stale_claim_s)
    if claim != "claimed":
        INGEST_DOCUMENTS.labels(status="duplicate").inc()
        log_event(logger, logging.INFO, "document skipped", doc_hash=doc_hash[:16],
                  source_file=path.name, reason=claim)
        return "duplicate" if claim == "duplicate" else "skipped"

    INGEST_IN_PROGRESS.inc()
    started = time.perf_counter()
    try:
        pages = parse_pdf(path)
        chunks = build_chunks(pages, count_tokens, cfg.chunk_size, cfg.overlap_pct)
        if not chunks:
            raise DocumentParseError("document produced no chunks")

        with STAGE_LATENCY.labels(stage="embed").time():
            vectors: list[list[float]] = []
            texts = [c.text for c in chunks]
            for offset in range(0, len(texts), cfg.embed_batch):
                vectors.extend(embed(texts[offset : offset + cfg.embed_batch]))
        if len(vectors) != len(chunks):
            raise RuntimeError("embedding service returned a different number of vectors")

        doc_id = doc_hash[:16]
        items = []
        for chunk, vector in zip(chunks, vectors):
            payload = {
                "doc_id": doc_id,
                "doc_hash": doc_hash,
                "source_file": path.name,
                "page_start": chunk.page_start,
                "page_end": chunk.page_end,
                "section": chunk.section,
                "chunk_index": chunk.chunk_index,
                "token_count": chunk.token_count,
                "text": chunk.text,
            }
            items.append((point_id_for(cfg.collection, doc_hash, chunk.chunk_index), vector, payload))
        with STAGE_LATENCY.labels(stage="ingest_document").time():
            for offset in range(0, len(items), UPSERT_BATCH):
                store.upsert(cfg.collection, items[offset : offset + UPSERT_BATCH])

        # Versioning: an edited file replaces its previous version in the index.
        for old_hash in manifest.indexed_hashes_for_path(cfg.collection, str(path), doc_hash):
            store.delete_document(cfg.collection, old_hash)
            manifest.mark_superseded(cfg.collection, old_hash)

        manifest.finish(cfg.collection, doc_hash, "indexed", chunks=len(chunks))
        INGEST_CHUNKS.inc(len(chunks))
        INGEST_DOCUMENTS.labels(status="indexed").inc()
        log_event(logger, logging.INFO, "document indexed", doc_id=doc_id, source_file=path.name,
                  pages=len(pages), chunks=len(chunks),
                  seconds=round(time.perf_counter() - started, 2))
        return "indexed"
    except (UpstreamUnavailable, QdrantUnavailable) as exc:
        # Infrastructure is down, not the document: release the claim and retry on the next scan.
        manifest.release(cfg.collection, doc_hash)
        INGEST_DOCUMENTS.labels(status="deferred").inc()
        log_event(logger, logging.WARNING, "document deferred, dependency unavailable",
                  source_file=path.name, error=str(exc)[:300])
        return "deferred"
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"[:500]
        manifest.finish(cfg.collection, doc_hash, "failed", error=error)
        INGEST_DOCUMENTS.labels(status="failed").inc()
        log_event(logger, logging.ERROR, "document failed", doc_hash=doc_hash[:16],
                  source_file=path.name, error=error,
                  expected=isinstance(exc, DocumentParseError))
        return "failed"
    finally:
        INGEST_IN_PROGRESS.dec()


from pathlib import Path

from app.core.replicas import UpstreamUnavailable
from app.core.vector_store import VectorStore
from app.ingestion.manifest import Manifest
from app.ingestion.pipeline import PipelineConfig, process_document
from app.ingestion.chunker import whitespace_token_counter
from scripts.make_sample_corpus import build


def _cfg():
    return PipelineConfig(collection="resilience", dim=4, chunk_size=128, overlap_pct=10,
                          retry_failed=False, stale_claim_s=900)


def _fake_embed(texts):
    return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


def test_outage_defers_document_and_next_scan_indexes_it(tmp_path):
    pdf = build(tmp_path)[0]
    store = VectorStore([":memory:"])
    store.ensure_collection("resilience", dim=4, shards=1, replication=1)
    manifest = Manifest(":memory:")

    def down(_texts):
        raise UpstreamUnavailable("embedding down")

    assert process_document(pdf, _cfg(), manifest, store, down, whitespace_token_counter) == "deferred"
    # The outage must not be recorded as a permanent failure: the next scan retries.
    assert process_document(pdf, _cfg(), manifest, store, _fake_embed, whitespace_token_counter) == "indexed"


def test_broken_document_is_recorded_as_failed_and_not_retried(tmp_path):
    bad = Path(tmp_path) / "broken.pdf"
    bad.write_text("not a pdf")
    store = VectorStore([":memory:"])
    store.ensure_collection("resilience", dim=4, shards=1, replication=1)
    manifest = Manifest(":memory:")
    assert process_document(bad, _cfg(), manifest, store, _fake_embed, whitespace_token_counter) == "failed"
    # Later scans skip it (no endless retry loop) until the file changes or retry is enabled.
    assert process_document(bad, _cfg(), manifest, store, _fake_embed, whitespace_token_counter) == "skipped"

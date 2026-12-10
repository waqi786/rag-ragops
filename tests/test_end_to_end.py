"""End-to-end check of the whole pipeline in one process: real embedding model,
real PDF parsing and chunking, in-memory Qdrant, the real gateway logic, and
the mock LLM called through an in-memory ASGI transport. Slow on the first run
because the embedding model is downloaded once (about 130 MB)."""

import json
import shutil

import httpx
import pytest

from app.core.clients import LocalEmbedder, LocalGenerator, LocalRetriever
from app.core.config import get_settings
from app.core.embeddings import EmbeddingModel
from app.core.llm import LLMClient
from app.core.schemas import QueryRequest
from app.core.vector_store import VectorStore
from app.ingestion.manifest import Manifest
from app.ingestion.pipeline import PipelineConfig, process_document
from app.ingestion.worker import make_token_counter
from app.services import mock_llm
from app.services.gateway import QueryService
from scripts.make_sample_corpus import build

COLLECTION = "e2e_policies"


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("e2e")
    settings = get_settings()
    model = EmbeddingModel.shared()
    store = VectorStore([":memory:"])
    store.ensure_collection(COLLECTION, settings.embedding_dim, shards=1, replication=1)
    manifest = Manifest(str(tmp / "manifest.db"))
    cfg = PipelineConfig(COLLECTION, settings.embedding_dim, chunk_size=128, overlap_pct=10,
                         retry_failed=False, stale_claim_s=900)
    embed = lambda texts: model.embed(texts, input_type="passage")  # noqa: E731
    counter = make_token_counter(settings.embedding_model)

    incoming = tmp / "incoming"
    incoming.mkdir()
    build(incoming)
    (incoming / "broken.pdf").write_text("not really a pdf")

    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=mock_llm.completion_payload(json.loads(request.content)))

    llm = LLMClient(settings, transport=httpx.MockTransport(mock_handler))
    service = QueryService(
        LocalEmbedder(model), LocalRetriever(store), LocalGenerator(llm), settings
    )
    return {"store": store, "manifest": manifest, "cfg": cfg, "embed": embed,
            "counter": counter, "incoming": incoming, "service": service, "tmp": tmp}


def test_ingestion_indexes_good_files_and_records_bad_one(stack):
    outcomes = {}
    for path in sorted(stack["incoming"].glob("*.pdf")):
        outcomes[path.name] = process_document(path, stack["cfg"], stack["manifest"], stack["store"],
                                               stack["embed"], stack["counter"])
    assert outcomes["synthetic_motor_policy.pdf"] == "indexed"
    assert outcomes["synthetic_home_policy.pdf"] == "indexed"
    assert outcomes["broken.pdf"] == "failed"
    assert stack["store"].count(COLLECTION) > 0


def test_rerunning_ingestion_does_not_duplicate(stack):
    before = stack["store"].count(COLLECTION)
    path = stack["incoming"] / "synthetic_motor_policy.pdf"
    assert process_document(path, stack["cfg"], stack["manifest"], stack["store"],
                            stack["embed"], stack["counter"]) == "duplicate"
    assert stack["store"].count(COLLECTION) == before


def test_same_content_under_new_name_is_duplicate(stack):
    copy = stack["incoming"] / "renamed_copy.pdf"
    shutil.copy(stack["incoming"] / "synthetic_motor_policy.pdf", copy)
    outcome = process_document(copy, stack["cfg"], stack["manifest"], stack["store"],
                               stack["embed"], stack["counter"])
    assert outcome == "duplicate"


def test_grounded_question_gets_cited_answer(stack):
    response = stack["service"].answer(
        QueryRequest(question="Is damage caused by flooding covered under the motor policy?",
                     include_contexts=True, collection=COLLECTION),
        request_id="e2e-1",
    )
    assert response.abstained is False, f"top scores too low for threshold: {response.contexts}"
    assert any(c.source_file == "synthetic_motor_policy.pdf" for c in response.citations)
    assert response.contexts and response.contexts[0].score > 0


def test_unrelated_question_abstains_without_hallucinating(stack):
    response = stack["service"].answer(
        QueryRequest(question="What is the price of Bitcoin today?", collection=COLLECTION), request_id="e2e-2"
    )
    assert response.abstained is True
    assert response.citations == []


def test_edited_document_supersedes_previous_version(stack):
    from app.ingestion.pipeline import sha256_file

    target = stack["incoming"] / "synthetic_travel_policy.pdf"
    old_hash = sha256_file(target)
    # Replace the file's content with a new version (different bytes, so a new hash).
    with target.open("ab") as handle:
        handle.write(b"\n%% version 2 marker\n")
    new_hash = sha256_file(target)
    assert new_hash != old_hash

    outcome = process_document(target, stack["cfg"], stack["manifest"], stack["store"],
                               stack["embed"], stack["counter"])
    assert outcome == "indexed"
    still_indexed = stack["manifest"].indexed_hashes_for_path(COLLECTION, str(target), current_hash="none")
    assert old_hash not in still_indexed
    assert new_hash in still_indexed

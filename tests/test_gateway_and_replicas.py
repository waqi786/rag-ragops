import httpx
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.replicas import ReplicaClient, UpstreamUnavailable
from app.core.schemas import QueryRequest
from app.services.gateway import QueryService, create_app


class FakeEmbedder:
    def embed_query(self, text):
        return [1.0, 0.0]

    def health(self):
        return True


class FakeRetriever:
    def __init__(self, hits):
        self.hits = hits

    def search(self, vector, limit, collection):
        return self.hits[:limit]

    def health(self):
        return True


class FakeGenerator:
    def __init__(self, answer="Flood damage is excluded [1].", fail=False):
        self.answer, self.fail, self.calls = answer, fail, 0

    def generate(self, question, contexts):
        self.calls += 1
        if self.fail:
            raise UpstreamUnavailable("generation down")
        abstained = self.answer == "INSUFFICIENT_CONTEXT"
        return {"answer": self.answer, "abstained": abstained, "model": "fake",
                "prompt_tokens": 10, "completion_tokens": 5, "cost_usd": 0.0, "latency_ms": 1.0}

    def health(self):
        return True


def _hit(score, doc="doc1", page=1):
    return {"id": f"p{score}", "score": score,
            "payload": {"doc_id": doc, "source_file": "motor.pdf", "page_start": page,
                        "page_end": page, "section": "3. Exclusions", "text": "Flood is excluded."}}


def _client(retriever, generator):
    service = QueryService(FakeEmbedder(), retriever, generator, get_settings())
    return TestClient(create_app(service))


def test_relevant_context_produces_cited_answer():
    client = _client(FakeRetriever([_hit(0.8)]), FakeGenerator())
    body = client.post("/query", json={"question": "Is flood covered by motor?"}).json()
    assert body["abstained"] is False
    assert body["citations"][0]["source_file"] == "motor.pdf"
    assert body["answer"].startswith("Flood damage")


def test_low_relevance_abstains_without_calling_llm():
    generator = FakeGenerator()
    client = _client(FakeRetriever([_hit(0.2)]), generator)
    body = client.post("/query", json={"question": "What is the price of Bitcoin today?"}).json()
    assert body["abstained"] is True
    assert body["abstain_reason"] == "low_relevance"
    assert generator.calls == 0


def test_no_results_abstains():
    body = _client(FakeRetriever([]), FakeGenerator()).post("/query", json={"question": "anything here"}).json()
    assert body["abstain_reason"] == "no_results"


def test_model_declared_insufficient_context_abstains():
    body = _client(FakeRetriever([_hit(0.7)]), FakeGenerator("INSUFFICIENT_CONTEXT")).post(
        "/query", json={"question": "Does the policy mention spacecraft?"}
    ).json()
    assert body["abstained"] is True
    assert body["abstain_reason"] == "model_insufficient_context"


def test_upstream_failure_returns_graceful_503():
    response = _client(FakeRetriever([_hit(0.8)]), FakeGenerator(fail=True)).post(
        "/query", json={"question": "Is flood covered?"}
    )
    assert response.status_code == 503
    assert response.json()["error"] == "service_unavailable"
    assert "request_id" in response.json()


def test_overlong_question_is_rejected():
    response = _client(FakeRetriever([]), FakeGenerator()).post("/query", json={"question": "x" * 5000})
    assert response.status_code == 422


def test_request_id_is_echoed_in_header():
    response = _client(FakeRetriever([]), FakeGenerator()).post(
        "/query", json={"question": "hello there"}, headers={"X-Request-ID": "abc123"}
    )
    assert response.headers["X-Request-ID"] == "abc123"


def test_query_request_model_validates_top_k():
    assert QueryRequest(question="valid question", top_k=3).top_k == 3


def test_replica_client_fails_over_to_healthy_replica(monkeypatch):
    seen = []

    def handler(request: httpx.Request):
        seen.append(request.url.host)
        if request.url.host == "10.0.0.1":
            return httpx.Response(503)  # broken replica
        return httpx.Response(200, json={"ok": True})

    client = ReplicaClient("http://embedding:8000", timeout_s=2, max_retries=1,
                           transport=httpx.MockTransport(handler))
    monkeypatch.setattr(client, "_addresses", lambda: ["10.0.0.1", "10.0.0.2"])
    response = client.request("POST", "/embed", json_body={})
    assert response.status_code == 200
    assert "10.0.0.2" in seen


def test_replica_client_raises_when_all_replicas_down(monkeypatch):
    client = ReplicaClient("http://embedding:8000", timeout_s=2, max_retries=1,
                           transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    monkeypatch.setattr(client, "_addresses", lambda: ["10.0.0.1", "10.0.0.2"])
    try:
        client.request("GET", "/healthz")
    except UpstreamUnavailable:
        return
    raise AssertionError("expected UpstreamUnavailable")

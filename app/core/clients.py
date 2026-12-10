"""Dependencies the gateway uses to reach the three pipeline stages.

HTTP* classes call the stage services over the network (Docker Compose).
Local* classes call the same code in-process (tests and the local smoke test).
The gateway does not know which one it has."""

from __future__ import annotations

from typing import Protocol

from app.core.embeddings import EmbeddingModel
from app.core.generation import run_generation
from app.core.llm import LLMClient
from app.core.replicas import ReplicaClient, UpstreamUnavailable
from app.core.vector_store import VectorStore


class Embedder(Protocol):
    def embed_query(self, text: str) -> list[float]: ...
    def health(self) -> bool: ...


class Retriever(Protocol):
    def search(self, vector: list[float], limit: int, collection: str) -> list[dict]: ...
    def health(self) -> bool: ...


class Generator(Protocol):
    def generate(self, question: str, contexts: list[dict]) -> dict: ...
    def health(self) -> bool: ...


# ---- HTTP implementations (container deployment) ----------------------------

class HttpEmbedder:
    def __init__(self, client: ReplicaClient) -> None:
        self._client = client

    def health(self) -> bool:
        return self._client.health()

    def embed_query(self, text: str) -> list[float]:
        response = self._client.request("POST", "/embed", json_body={"texts": [text], "input_type": "query"})
        if response.status_code != 200:
            raise UpstreamUnavailable(f"embedding service returned HTTP {response.status_code}")
        return response.json()["vectors"][0]


class HttpRetriever:
    def __init__(self, client: ReplicaClient) -> None:
        self._client = client

    def health(self) -> bool:
        return self._client.health()

    def search(self, vector: list[float], limit: int, collection: str) -> list[dict]:
        response = self._client.request(
            "POST", "/search", json_body={"vector": vector, "limit": limit, "collection": collection}
        )
        if response.status_code != 200:
            raise UpstreamUnavailable(f"retrieval service returned HTTP {response.status_code}")
        return response.json()["hits"]


class HttpGenerator:
    def __init__(self, client: ReplicaClient) -> None:
        self._client = client

    def health(self) -> bool:
        return self._client.health()

    def generate(self, question: str, contexts: list[dict]) -> dict:
        response = self._client.request(
            "POST", "/generate", json_body={"question": question, "contexts": contexts}
        )
        if response.status_code != 200:
            raise UpstreamUnavailable(f"generation service returned HTTP {response.status_code}")
        return response.json()


# ---- In-process implementations (tests and local smoke test) ----------------

class LocalEmbedder:
    def __init__(self, model: EmbeddingModel) -> None:
        self._model = model

    def health(self) -> bool:
        return True

    def embed_query(self, text: str) -> list[float]:
        return self._model.embed([text], input_type="query")[0]


class LocalRetriever:
    def __init__(self, store: VectorStore) -> None:
        self._store = store

    def health(self) -> bool:
        return True

    def search(self, vector: list[float], limit: int, collection: str) -> list[dict]:
        return self._store.search(collection, vector, limit)


class LocalGenerator:
    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    def health(self) -> bool:
        return True

    def generate(self, question: str, contexts: list[dict]) -> dict:
        return run_generation(self._llm, question, contexts)

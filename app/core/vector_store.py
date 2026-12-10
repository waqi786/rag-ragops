"""Qdrant access with node failover.

QDRANT_URLS may list several cluster nodes. Each call tries the nodes in order
and uses the first one that answers. Two special forms run without a Qdrant server:
  :memory:          in-process Qdrant (unit tests)
  local:./folder    Qdrant stored on disk (run without Docker, one process at a time)
"""

from __future__ import annotations

import logging
import threading
import uuid
import warnings

from qdrant_client import QdrantClient, models

logger = logging.getLogger(__name__)

MEMORY = ":memory:"
LOCAL_PREFIX = "local:"


class QdrantUnavailable(Exception):
    pass


class VectorStore:
    _memory_client: QdrantClient | None = None
    _memory_lock = threading.Lock()

    def __init__(self, urls: list[str], api_key: str | None = None, timeout_s: int = 10) -> None:
        self._urls = urls
        self._api_key = api_key
        self._timeout_s = timeout_s
        self._clients: dict[str, QdrantClient] = {}

    def _client(self, url: str) -> QdrantClient:
        if url == MEMORY:
            with VectorStore._memory_lock:
                if VectorStore._memory_client is None:
                    VectorStore._memory_client = QdrantClient(location=MEMORY)
                return VectorStore._memory_client
        if url.startswith(LOCAL_PREFIX):
            # Embedded Qdrant stored on disk. Single process only (file lock), for
            # running without Docker. Use the Compose cluster for anything multi-process.
            if url not in self._clients:
                self._clients[url] = QdrantClient(path=url[len(LOCAL_PREFIX):])
            return self._clients[url]
        if url not in self._clients:
            self._clients[url] = QdrantClient(
                url=url, api_key=self._api_key, timeout=self._timeout_s
            )
        return self._clients[url]

    def _call(self, operation: str, fn):
        errors: list[str] = []
        for url in self._urls:
            try:
                return fn(self._client(url))
            except Exception as exc:  # any transport or API error: try next node
                errors.append(f"{url}: {type(exc).__name__}")
                logger.warning(
                    "qdrant node failed, trying next",
                    extra={"fields": {"operation": operation, "node": url, "error": type(exc).__name__}},
                )
        raise QdrantUnavailable(f"{operation} failed on all nodes ({'; '.join(errors)})")

    def ensure_collection(self, name: str, dim: int, shards: int, replication: int) -> None:
        def create(client: QdrantClient):
            if client.collection_exists(name):
                return
            client.create_collection(
                collection_name=name,
                vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
                shard_number=shards,
                replication_factor=replication,
            )
            with warnings.catch_warnings():
                # Local (on-disk) Qdrant ignores payload indexes, which is harmless there.
                warnings.filterwarnings("ignore", message="Payload indexes have no effect")
                client.create_payload_index(
                    collection_name=name,
                    field_name="doc_hash",
                    field_schema=models.PayloadSchemaType.KEYWORD,
                )

        self._call("ensure_collection", create)

    def upsert(self, collection: str, items: list[tuple[str, list[float], dict]]) -> None:
        points = [
            models.PointStruct(id=point_id, vector=vector, payload=payload)
            for point_id, vector, payload in items
        ]
        self._call(
            "upsert",
            lambda c: c.upsert(collection_name=collection, points=points, wait=True),
        )

    def search(
        self, collection: str, vector: list[float], limit: int, score_threshold: float | None = None
    ) -> list[dict]:
        def query(client: QdrantClient):
            result = client.query_points(
                collection_name=collection,
                query=vector,
                limit=limit,
                score_threshold=score_threshold,
                with_payload=True,
            )
            return [
                {"id": str(p.id), "score": float(p.score), "payload": dict(p.payload or {})}
                for p in result.points
            ]

        return self._call("search", query)

    def delete_document(self, collection: str, doc_hash: str) -> None:
        selector = models.FilterSelector(
            filter=models.Filter(
                must=[models.FieldCondition(key="doc_hash", match=models.MatchValue(value=doc_hash))]
            )
        )
        self._call(
            "delete_document",
            lambda c: c.delete(collection_name=collection, points_selector=selector, wait=True),
        )

    def count(self, collection: str) -> int:
        return self._call(
            "count", lambda c: c.count(collection_name=collection, exact=True).count
        )

    def ping(self) -> bool:
        try:
            self._call("ping", lambda c: c.get_collections())
            return True
        except QdrantUnavailable:
            return False


def point_id_for(collection: str, doc_hash: str, chunk_index: int) -> str:
    """Deterministic IDs make re-indexing the same chunk an overwrite, not a duplicate."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{collection}:{doc_hash}:{chunk_index}"))

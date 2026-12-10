"""Retrieval service: nearest-neighbour search over Qdrant. Stateless, replicable.
Qdrant node failover is handled inside VectorStore."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.http_app import instrument
from app.core.logging_utils import configure_logging, log_event
from app.core.schemas import SearchHit, SearchRequest, SearchResponse
from app.core.vector_store import QdrantUnavailable, VectorStore

logger = logging.getLogger("retrieval")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    yield


app = FastAPI(title="Retrieval service", version="1.0.0", lifespan=lifespan)
instrument(app)
_store: VectorStore | None = None


def store() -> VectorStore:
    global _store
    if _store is None:
        s = get_settings()
        _store = VectorStore(s.qdrant_urls, api_key=s.qdrant_api_key)
    return _store


@app.post("/search", response_model=SearchResponse)
def search(body: SearchRequest):
    s = get_settings()
    if len(body.vector) != s.embedding_dim:
        raise HTTPException(status_code=422, detail=f"vector must have {s.embedding_dim} dimensions")
    collection = body.collection or s.collection_name
    try:
        hits = store().search(collection, body.vector, body.limit)
    except QdrantUnavailable as exc:
        log_event(logger, logging.ERROR, "qdrant unavailable", error=str(exc)[:300])
        raise HTTPException(status_code=503, detail="vector database unavailable")
    return SearchResponse(hits=[SearchHit(**h) for h in hits])


@app.get("/readyz", include_in_schema=False)
def readyz():
    ok = store().ping()
    return JSONResponse(status_code=200 if ok else 503, content={"ready": ok})

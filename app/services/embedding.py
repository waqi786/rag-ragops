"""Embedding service: turns text into vectors. Stateless, so it can be replicated."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.embeddings import EmbeddingModel
from app.core.http_app import instrument
from app.core.logging_utils import configure_logging
from app.core.metrics import STAGE_LATENCY
from app.core.schemas import EmbedRequest, EmbedResponse

MAX_TEXT_CHARS = 8000


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    EmbeddingModel.shared()  # load weights once at startup, not on the first request
    yield


app = FastAPI(title="Embedding service", version="1.0.0", lifespan=lifespan)
instrument(app)


@app.post("/embed", response_model=EmbedResponse)
def embed(body: EmbedRequest):
    if any(len(t) > MAX_TEXT_CHARS for t in body.texts):
        raise HTTPException(status_code=422, detail=f"each text must be at most {MAX_TEXT_CHARS} characters")
    model = EmbeddingModel.shared()
    with STAGE_LATENCY.labels(stage="embed_model").time():
        vectors = model.embed(body.texts, input_type=body.input_type)
    return EmbedResponse(vectors=vectors, dim=model.dim)


@app.get("/readyz", include_in_schema=False)
def readyz():
    loaded = EmbeddingModel._instance is not None
    return JSONResponse(status_code=200 if loaded else 503, content={"ready": loaded, "model": get_settings().embedding_model})

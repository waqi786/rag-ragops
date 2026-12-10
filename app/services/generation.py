"""Generation service: grounded answer with citations and abstention, via any
OpenAI-compatible LLM. Stateless, replicable. LLM outages return 503 after
bounded retries."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.generation import run_generation
from app.core.http_app import instrument
from app.core.llm import LLMClient, LLMUnavailable
from app.core.logging_utils import configure_logging, log_event
from app.core.schemas import GenerateRequest, GenerateResponse

logger = logging.getLogger("generation")
_llm: LLMClient | None = None


def llm() -> LLMClient:
    global _llm
    if _llm is None:
        _llm = LLMClient(get_settings())
    return _llm


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    yield


app = FastAPI(title="Generation service", version="1.0.0", lifespan=lifespan)
instrument(app)


@app.post("/generate", response_model=GenerateResponse)
def generate(body: GenerateRequest):
    try:
        result = run_generation(llm(), body.question, [c.model_dump() for c in body.contexts])
    except LLMUnavailable as exc:
        log_event(logger, logging.ERROR, "llm unavailable", error=str(exc)[:300])
        raise HTTPException(status_code=503, detail="llm_unavailable")
    return GenerateResponse(**result)


@app.get("/readyz", include_in_schema=False)
def readyz():
    s = get_settings()
    return JSONResponse(content={"ready": True, "model": s.llm_model, "provider_url": s.llm_base_url})

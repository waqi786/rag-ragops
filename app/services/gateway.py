"""Online pipeline: the API gateway.

Flow per query: validate -> (cache) -> embed -> retrieve -> threshold check
-> generate with citations -> respond. Queries with no sufficiently relevant
context are abstained before any LLM call, which saves cost and avoids
unsupported answers."""

from __future__ import annotations

import hashlib
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.core.cache import AnswerCache
from app.core.clients import (
    Embedder,
    Generator,
    HttpEmbedder,
    HttpGenerator,
    HttpRetriever,
    Retriever,
)
from app.core.config import Settings, get_settings
from app.core.http_app import instrument
from app.core.logging_utils import configure_logging, log_event
from app.core.metrics import ABSTENTIONS, RETRIEVED_CHUNKS, STAGE_LATENCY
from app.core.replicas import ReplicaClient, UpstreamUnavailable
from app.core.schemas import Citation, ContextChunk, QueryRequest, QueryResponse

logger = logging.getLogger("gateway")

ABSTAIN_MESSAGE = (
    "I could not find enough information in the indexed policy documents to answer this question."
)
UNAVAILABLE_MESSAGE = "The service is temporarily unavailable. Please try again shortly."


class QueryService:
    def __init__(
        self,
        embedder: Embedder,
        retriever: Retriever,
        generator: Generator,
        settings: Settings,
        cache: AnswerCache | None = None,
    ) -> None:
        self._embedder = embedder
        self._retriever = retriever
        self._generator = generator
        self._s = settings
        self._cache = cache

    def answer(self, req: QueryRequest, request_id: str) -> QueryResponse:
        question = req.question.strip()
        top_k = min(req.top_k or self._s.top_k, self._s.max_top_k)
        collection = req.collection or self._s.collection_name
        cache_key = "rag:" + hashlib.sha256(f"{collection}|{top_k}|{question}".encode()).hexdigest()
        use_cache = self._cache is not None and not req.include_contexts and req.collection is None

        if use_cache:
            cached = self._cache.get(cache_key)
            if cached is not None:
                cached.update(request_id=request_id, cached=True, timings_ms={"cache_ms": 0.0})
                return QueryResponse(**cached)

        timings: dict[str, float] = {}

        started = time.perf_counter()
        vector = self._embedder.embed_query(question)
        timings["embed_ms"] = _ms(started)
        STAGE_LATENCY.labels(stage="embed").observe(timings["embed_ms"] / 1000)

        started = time.perf_counter()
        hits = self._retriever.search(vector, top_k, collection)
        timings["retrieve_ms"] = _ms(started)
        STAGE_LATENCY.labels(stage="retrieve").observe(timings["retrieve_ms"] / 1000)
        RETRIEVED_CHUNKS.observe(len(hits))

        relevant = [h for h in hits if h["score"] >= self._s.score_threshold]
        reason: str | None = None
        if not hits:
            reason = "no_results"
        elif not relevant:
            reason = "low_relevance"

        if reason is None:
            contexts = [_to_context(h) for h in relevant]
            started = time.perf_counter()
            generated = self._generator.generate(question, [c.model_dump() for c in contexts])
            timings["generate_ms"] = _ms(started)
            STAGE_LATENCY.labels(stage="generate").observe(timings["generate_ms"] / 1000)
            if generated["abstained"]:
                reason = "model_insufficient_context"
            answer_text = generated["answer"]
        else:
            contexts = []
            answer_text = ABSTAIN_MESSAGE

        if reason is not None:
            ABSTENTIONS.labels(reason=reason).inc()
            answer_text = ABSTAIN_MESSAGE

        citations = _citations(contexts)
        response = QueryResponse(
            request_id=request_id,
            answer=answer_text,
            abstained=reason is not None,
            abstain_reason=reason,
            citations=citations,
            contexts=contexts if req.include_contexts else None,
            cached=False,
            timings_ms={k: round(v, 2) for k, v in timings.items()},
        )

        if use_cache and reason is None:
            self._cache.set(cache_key, response.model_dump(exclude={"request_id", "cached", "timings_ms"}))

        log_event(
            logger,
            logging.INFO,
            "query answered" if reason is None else "query abstained",
            request_id=request_id,
            question_sha256=hashlib.sha256(question.encode()).hexdigest()[:12],
            question_chars=len(question),
            collection=collection,
            top_k=top_k,
            retrieved_doc_ids=[h["payload"].get("doc_id") for h in hits],
            top_score=round(hits[0]["score"], 4) if hits else None,
            abstained=reason is not None,
            abstain_reason=reason,
            timings_ms=response.timings_ms,
        )
        return response


    def check_ready(self) -> dict[str, bool]:
        return {
            "embedding": self._embedder.health(),
            "retrieval": self._retriever.health(),
            "generation": self._generator.health(),
        }


def _ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000


def _to_context(hit: dict) -> ContextChunk:
    p = hit["payload"]
    return ContextChunk(
        doc_id=str(p.get("doc_id", "")),
        source_file=str(p.get("source_file", "")),
        page_start=int(p.get("page_start", 0)),
        page_end=int(p.get("page_end", 0)),
        section=p.get("section"),
        score=float(hit["score"]),
        text=str(p.get("text", "")),
    )


def _citations(contexts: list[ContextChunk]) -> list[Citation]:
    seen: set[tuple[str, int]] = set()
    out: list[Citation] = []
    for c in contexts:
        key = (c.doc_id, c.page_start)
        if key in seen:
            continue
        seen.add(key)
        out.append(
            Citation(
                doc_id=c.doc_id,
                source_file=c.source_file,
                page_start=c.page_start,
                page_end=c.page_end,
                section=c.section,
                score=round(c.score, 4),
            )
        )
    return out


def build_http_service(settings: Settings) -> QueryService:
    cache = None
    if settings.redis_url:
        try:
            cache = AnswerCache(settings.redis_url, settings.cache_ttl_s)
        except Exception as exc:  # Redis is optional
            log_event(logger, logging.WARNING, "answer cache disabled", error=type(exc).__name__)
    return QueryService(
        embedder=HttpEmbedder(ReplicaClient(settings.embedding_url, settings.http_timeout_s, settings.http_max_retries)),
        retriever=HttpRetriever(ReplicaClient(settings.retrieval_url, settings.http_timeout_s, settings.http_max_retries)),
        # Generation already has a bounded provider retry budget; try each service replica once.
        generator=HttpGenerator(ReplicaClient(settings.generation_url, settings.llm_timeout_s * 3, 0)),
        settings=settings,
        cache=cache,
    )


def create_app(service: QueryService | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging()
        yield

    app = FastAPI(
        title="RAG API gateway",
        version="1.0.0",
        description="Grounded, cited answers over insurance policy documents.",
        lifespan=lifespan,
    )
    instrument(app)
    deps = service or build_http_service(get_settings())

    @app.post("/query", response_model=QueryResponse)
    def query(body: QueryRequest, request: Request):
        s = get_settings()
        if len(body.question) > s.max_question_chars:
            raise HTTPException(status_code=422, detail="question is too long")
        request_id = request.state.request_id
        try:
            return deps.answer(body, request_id)
        except UpstreamUnavailable as exc:
            log_event(logger, logging.ERROR, "upstream unavailable", request_id=request_id, error=str(exc))
            return JSONResponse(
                status_code=503,
                content={"error": "service_unavailable", "message": UNAVAILABLE_MESSAGE, "request_id": request_id},
            )

    @app.get("/readyz", include_in_schema=False)
    def readyz():
        checks = deps.check_ready()
        status = 200 if all(checks.values()) else 503
        return JSONResponse(status_code=status, content={"ready": status == 200, "checks": checks})

    return app


app = create_app()

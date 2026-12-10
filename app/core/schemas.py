"""Request and response models shared between services."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Citation(BaseModel):
    doc_id: str
    source_file: str
    page_start: int
    page_end: int
    section: str | None = None
    score: float


class ContextChunk(BaseModel):
    doc_id: str
    source_file: str
    page_start: int
    page_end: int
    section: str | None = None
    score: float
    text: str


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=128)
    input_type: str = Field(default="passage", pattern="^(passage|query)$")


class EmbedResponse(BaseModel):
    vectors: list[list[float]]
    dim: int


class SearchRequest(BaseModel):
    vector: list[float]
    limit: int = Field(default=5, ge=1, le=50)
    collection: str | None = None


class SearchHit(BaseModel):
    id: str
    score: float
    payload: dict


class SearchResponse(BaseModel):
    hits: list[SearchHit]


class GenerateRequest(BaseModel):
    question: str
    contexts: list[ContextChunk]


class GenerateResponse(BaseModel):
    answer: str
    abstained: bool
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_ms: float


class QueryRequest(BaseModel):
    question: str = Field(min_length=3)
    top_k: int | None = Field(default=None, ge=1)
    collection: str | None = None
    include_contexts: bool = False


class QueryResponse(BaseModel):
    request_id: str
    answer: str
    abstained: bool
    abstain_reason: str | None = None
    citations: list[Citation]
    contexts: list[ContextChunk] | None = None
    cached: bool = False
    timings_ms: dict[str, float]

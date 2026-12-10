"""Deterministic OpenAI-compatible stand-in for an LLM API.

Use it for infrastructure tests: scaling, load balancing, failover, and the
fault-injection scenarios. Its answers are not real RAG answers, so report
results from it separately from real end-to-end runs (the assignment asks for this).

Behaviour:
- No context block in the prompt -> replies INSUFFICIENT_CONTEXT.
- Otherwise quotes the first excerpt and cites [1].
- MOCK_LLM_LATENCY_MS adds latency; MOCK_LLM_ERROR_RATE injects HTTP 503s."""

from __future__ import annotations

import asyncio
import random
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.http_app import instrument
from app.core.prompts import INSUFFICIENT

app = FastAPI(title="Mock LLM (infrastructure testing only)", version="1.0.0")
instrument(app)


def _answer_for(prompt: str) -> str:
    if "[1] source:" not in prompt:
        return INSUFFICIENT
    start = prompt.find("[1] source:")
    excerpt = prompt[start:].split("\n", 1)[1] if "\n" in prompt[start:] else ""
    excerpt = excerpt.split("\n\n[2]", 1)[0].strip().replace("\n", " ")
    return f"According to the policy excerpt [1], {excerpt[:220]}"


def completion_payload(body: dict) -> dict:
    """Pure function: OpenAI-style chat completion for a request body."""
    prompt = "\n".join(m.get("content", "") for m in body.get("messages", []))
    answer = _answer_for(prompt)
    prompt_tokens = len(prompt.split())
    completion_tokens = len(answer.split())
    return {
        "id": f"mock-{uuid.uuid4().hex[:12]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": body.get("model", "mock-model"),
        "choices": [{"index": 0, "message": {"role": "assistant", "content": answer}, "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    s = get_settings()
    body = await request.json()
    if random.random() < s.mock_llm_error_rate:
        return JSONResponse(status_code=503, content={"error": {"message": "mock injected failure"}})
    await asyncio.sleep((s.mock_llm_latency_ms + random.uniform(0, s.mock_llm_latency_ms * 0.2)) / 1000)
    return completion_payload(body)

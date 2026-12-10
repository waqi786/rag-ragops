"""Answer generation with abstention. Shared by the generation service and by the
in-process local stack, so both behave identically."""

from __future__ import annotations

import time

from app.core.llm import LLMClient
from app.core.prompts import INSUFFICIENT, build_messages, is_abstention


def run_generation(llm: LLMClient, question: str, contexts: list[dict]) -> dict:
    started = time.perf_counter()
    if not contexts:
        # Nothing retrieved: abstain without spending any tokens.
        return {
            "answer": INSUFFICIENT,
            "abstained": True,
            "model": "none",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cost_usd": 0.0,
            "latency_ms": 0.0,
        }
    result = llm.chat(build_messages(question, contexts))
    abstained = is_abstention(result.text) or not result.text
    return {
        "answer": INSUFFICIENT if abstained else result.text,
        "abstained": abstained,
        "model": result.model,
        "prompt_tokens": result.prompt_tokens,
        "completion_tokens": result.completion_tokens,
        "cost_usd": result.cost_usd,
        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
    }

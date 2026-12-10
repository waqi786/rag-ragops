"""Chat LLM client for any OpenAI-compatible endpoint (OpenAI, Groq, Gemini's
OpenAI-compatible endpoint, or the bundled mock). Retries are bounded and use
exponential backoff with jitter. Keys are sent only in the Authorization
header and are never logged."""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass

import httpx

from app.core.config import Settings
from app.core.metrics import LLM_COST_USD, LLM_ERRORS, LLM_TOKENS

logger = logging.getLogger(__name__)
RETRIABLE = {429, 500, 502, 503, 504}


class LLMUnavailable(Exception):
    """Raised after the retry budget is spent or on a non-retriable provider error."""


@dataclass
class LLMResult:
    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float


class LLMClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        headers = {"Authorization": f"Bearer {settings.llm_api_key}"} if settings.llm_api_key else {}
        self._client = httpx.Client(
            base_url=settings.llm_base_url.rstrip("/"),
            timeout=settings.llm_timeout_s,
            headers=headers,
            transport=transport,
        )
        self._model = settings.llm_model
        self._max_retries = settings.llm_max_retries
        self._max_output = settings.llm_max_output_tokens
        self._price_in = settings.llm_price_in_per_mtok
        self._price_out = settings.llm_price_out_per_mtok

    def chat(self, messages: list[dict]) -> LLMResult:
        body = {
            "model": self._model,
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": self._max_output,
        }
        last_reason = "unknown"
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.post("/chat/completions", json=body)
            except httpx.HTTPError as exc:
                last_reason = type(exc).__name__
            else:
                if response.status_code == 200:
                    return self._parse(response.json())
                if response.status_code not in RETRIABLE:
                    LLM_ERRORS.labels(reason=f"http_{response.status_code}").inc()
                    raise LLMUnavailable(f"provider rejected request with HTTP {response.status_code}")
                last_reason = f"http_{response.status_code}"
            LLM_ERRORS.labels(reason=last_reason).inc()
            if attempt < self._max_retries:
                time.sleep(min(8.0, 0.5 * (2**attempt)) + random.uniform(0, 0.25))
        raise LLMUnavailable(f"provider unavailable after retries ({last_reason})")

    def _parse(self, data: dict) -> LLMResult:
        choice = data["choices"][0]["message"]["content"] or ""
        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens", 0))
        completion_tokens = int(usage.get("completion_tokens", 0))
        cost = (prompt_tokens * self._price_in + completion_tokens * self._price_out) / 1_000_000
        LLM_TOKENS.labels(direction="input").inc(prompt_tokens)
        LLM_TOKENS.labels(direction="output").inc(completion_tokens)
        LLM_COST_USD.inc(cost)
        return LLMResult(
            text=choice.strip(),
            model=data.get("model", self._model),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost,
        )

    def close(self) -> None:
        self._client.close()

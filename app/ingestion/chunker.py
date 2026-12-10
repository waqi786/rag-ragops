"""Token-aware chunking with overlap and section tracking.

Words are the atomic units. Each word is counted with the embedding model's
tokenizer, so a chunk_size of 512 means at most 512 model tokens. Overlap is a
percentage of the chunk size, carried from the end of one chunk into the next."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Callable

from app.ingestion.pdf_parser import PageText

_HEADING_PATTERNS = [
    re.compile(r"^\d+(\.\d+)*\.?\s+[A-Z][A-Za-z ,&'()/-]{2,100}$"),  # "3.2 Exclusions"
    re.compile(r"^(SECTION|ARTICLE|CLAUSE|PART)\b.{0,100}$", re.IGNORECASE),
]


def is_heading(line: str) -> bool:
    if len(line) > 120:
        return False
    if line.isupper() and 3 <= len(line) <= 80 and any(c.isalpha() for c in line):
        return True
    return any(p.match(line) for p in _HEADING_PATTERNS)


@dataclass(frozen=True)
class Chunk:
    chunk_index: int
    text: str
    page_start: int
    page_end: int
    section: str | None
    token_count: int


@dataclass(frozen=True)
class _Unit:
    word: str
    page: int
    section: str | None
    tokens: int


TokenCounter = Callable[[list[str]], list[int]]


def whitespace_token_counter(words: list[str]) -> list[int]:
    """Fallback counter for tests. Production uses the embedding tokenizer."""
    return [max(1, len(w) // 4) for w in words]


def build_chunks(
    pages: list[PageText],
    count_tokens: TokenCounter,
    chunk_size: int,
    overlap_pct: int,
) -> list[Chunk]:
    if chunk_size < 16:
        raise ValueError("chunk_size must be at least 16 tokens")
    if not 0 <= overlap_pct < 50:
        raise ValueError("overlap_pct must be in [0, 50)")

    words: list[str] = []
    located: list[tuple[int, str | None]] = []
    section: str | None = None
    for page in pages:
        for line in page.text.splitlines():
            if is_heading(line):
                section = line.strip()[:120]
            for word in line.split():
                words.append(word)
                located.append((page.page, section))
    if not words:
        return []

    counts = count_tokens(words)
    units = [
        _Unit(word=w, page=page, section=sec, tokens=max(1, c))
        for w, (page, sec), c in zip(words, located, counts)
    ]

    overlap_budget = int(chunk_size * overlap_pct / 100)
    chunks: list[Chunk] = []
    start = 0
    while start < len(units):
        end, total = start, 0
        while end < len(units) and total + units[end].tokens <= chunk_size:
            total += units[end].tokens
            end += 1
        if end == start:  # a single oversized unit: keep it rather than loop forever
            total = units[start].tokens
            end = start + 1
        window = units[start:end]
        # Label the chunk with the section that covers most of its words, so a chunk
        # that starts just before a heading still gets the section it mostly belongs to.
        sections = [u.section for u in window if u.section]
        section = Counter(sections).most_common(1)[0][0] if sections else None
        chunks.append(
            Chunk(
                chunk_index=len(chunks),
                text=" ".join(u.word for u in window),
                page_start=window[0].page,
                page_end=window[-1].page,
                section=section,
                token_count=total,
            )
        )
        if end >= len(units):
            break
        new_start, carried = end, 0
        while new_start > start + 1 and carried + units[new_start - 1].tokens <= overlap_budget:
            new_start -= 1
            carried += units[new_start].tokens
        start = new_start
    return chunks

"""PDF parsing with clear failure modes. Any document that cannot be parsed
raises DocumentParseError, which the pipeline records and logs without
crashing the worker."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader


class DocumentParseError(Exception):
    pass


@dataclass(frozen=True)
class PageText:
    page: int
    text: str


_WHITESPACE = re.compile(r"[ \t ]+")
_PAGE_NUMBER_ONLY = re.compile(r"^\s*(page\s*)?\d+(\s*(of|/)\s*\d+)?\s*$", re.IGNORECASE)


def clean_page_text(raw: str) -> list[str]:
    lines = []
    for line in raw.splitlines():
        line = _WHITESPACE.sub(" ", line).strip()
        if line and not _PAGE_NUMBER_ONLY.match(line):
            lines.append(line)
    return lines


def parse_pdf(path: Path) -> list[PageText]:
    try:
        with path.open("rb") as handle:
            if handle.read(5) != b"%PDF-":
                raise DocumentParseError("file does not start with a PDF header")
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:
                raise DocumentParseError("encrypted PDF needs a password") from exc
        page_lines = []
        for index, page in enumerate(reader.pages, start=1):
            page_lines.append((index, clean_page_text(page.extract_text() or "")))
    except DocumentParseError:
        raise
    except Exception as exc:  # pypdf raises many exception types for corrupt files
        raise DocumentParseError(f"cannot read PDF: {type(exc).__name__}: {exc}") from exc

    if not any(lines for _, lines in page_lines):
        raise DocumentParseError("no extractable text (scanned PDF needs OCR)")

    # Drop running headers and footers: short lines that appear on at least half
    # of the pages (and at least twice) in a multi-page document.
    repeated: set[str] = set()
    if len(page_lines) >= 2:
        counts = Counter(line for _, lines in page_lines for line in set(lines))
        threshold = max(2, len(page_lines) / 2)
        repeated = {line for line, n in counts.items() if n >= threshold and len(line) < 120}

    return [
        PageText(page=index, text="\n".join(line for line in lines if line not in repeated))
        for index, lines in page_lines
    ]

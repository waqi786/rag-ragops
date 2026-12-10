import pytest

from app.ingestion.chunker import build_chunks, is_heading, whitespace_token_counter
from app.ingestion.pdf_parser import PageText


def _pages(*texts: str) -> list[PageText]:
    return [PageText(page=i, text=t) for i, t in enumerate(texts, start=1)]


def test_chunks_never_exceed_budget():
    words = " ".join(f"word{i}" for i in range(2000))
    chunks = build_chunks(_pages(words), whitespace_token_counter, chunk_size=64, overlap_pct=0)
    assert chunks
    assert all(c.token_count <= 64 for c in chunks)


def test_overlap_repeats_tail_words_between_neighbours():
    words = " ".join(f"w{i}" for i in range(400))
    chunks = build_chunks(_pages(words), lambda ws: [1] * len(ws), chunk_size=100, overlap_pct=20)
    first, second = chunks[0].text.split(), chunks[1].text.split()
    assert first[-20:] == second[:20]


def test_zero_overlap_has_no_repeats():
    words = " ".join(f"w{i}" for i in range(300))
    chunks = build_chunks(_pages(words), lambda ws: [1] * len(ws), chunk_size=100, overlap_pct=0)
    joined = " ".join(c.text for c in chunks).split()
    assert joined == words.split()


def test_section_and_page_metadata_are_tracked():
    text = "3. Exclusions\nFlood damage is excluded.\n4. Claims\nSubmit the form."
    # Four tokens per word and a budget of 16 forces four words per chunk.
    chunks = build_chunks(_pages("1. Cover\nCovered text.", text), lambda ws: [4] * len(ws), 16, 0)
    assert chunks[0].section == "1. Cover"
    assert chunks[-1].page_end == 2
    assert chunks[-1].section == "4. Claims"


def test_invalid_parameters_are_rejected():
    with pytest.raises(ValueError):
        build_chunks(_pages("a b c"), lambda ws: [1] * len(ws), chunk_size=4, overlap_pct=10)
    with pytest.raises(ValueError):
        build_chunks(_pages("a b c"), lambda ws: [1] * len(ws), chunk_size=64, overlap_pct=60)


@pytest.mark.parametrize("line,expected", [
    ("3.2 Exclusions", True),
    ("EXCLUSIONS AND LIMITS", True),
    ("Flood damage is excluded.", False),
])
def test_heading_detection(line, expected):
    assert is_heading(line) is expected

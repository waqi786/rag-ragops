import pytest

from app.ingestion.manifest import Manifest
from app.ingestion.pdf_parser import DocumentParseError, clean_page_text, parse_pdf
from scripts.make_sample_corpus import build


def test_parses_sample_pdf_pages(tmp_path):
    paths = build(tmp_path)
    pages = parse_pdf(paths[0])
    assert len(pages) == 2
    assert "Damage caused by flooding" in pages[1].text


def test_non_pdf_file_named_pdf_is_rejected(tmp_path):
    bad = tmp_path / "fake.pdf"
    bad.write_text("this is not a pdf")
    with pytest.raises(DocumentParseError):
        parse_pdf(bad)


def test_empty_file_is_rejected(tmp_path):
    empty = tmp_path / "empty.pdf"
    empty.write_bytes(b"")
    with pytest.raises(DocumentParseError):
        parse_pdf(empty)


def test_page_numbers_and_blank_lines_are_removed():
    lines = clean_page_text("Real text\n\n  Page 3 of 9 \n   spaced   out  ")
    assert lines == ["Real text", "spaced out"]


def test_claim_lifecycle(tmp_path):
    m = Manifest(str(tmp_path / "m.db"))
    assert m.claim("c", "h1", "/a.pdf", retry_failed=False, stale_after_s=900) == "claimed"
    # A second worker seeing the same file while it is processing gets 'duplicate'.
    assert m.claim("c", "h1", "/a.pdf", retry_failed=False, stale_after_s=900) == "duplicate"
    m.finish("c", "h1", "indexed", chunks=4)
    assert m.claim("c", "h1", "/copy.pdf", retry_failed=False, stale_after_s=900) == "duplicate"


def test_failed_documents_are_not_retried_by_default(tmp_path):
    m = Manifest(str(tmp_path / "m.db"))
    m.claim("c", "bad", "/bad.pdf", retry_failed=False, stale_after_s=900)
    m.finish("c", "bad", "failed", error="corrupt")
    assert m.claim("c", "bad", "/bad.pdf", retry_failed=False, stale_after_s=900) == "failed"
    assert m.claim("c", "bad", "/bad.pdf", retry_failed=True, stale_after_s=900) == "claimed"


def test_stale_processing_claim_is_taken_over(tmp_path):
    m = Manifest(str(tmp_path / "m.db"))
    m.claim("c", "h2", "/a.pdf", retry_failed=False, stale_after_s=900)
    # Simulate a crashed worker: claim is older than the stale window.
    assert m.claim("c", "h2", "/a.pdf", retry_failed=False, stale_after_s=-1) == "claimed"


def test_versions_are_tracked_per_path(tmp_path):
    m = Manifest(str(tmp_path / "m.db"))
    m.claim("c", "v1", "/policy.pdf", False, 900)
    m.finish("c", "v1", "indexed", chunks=3)
    assert m.indexed_hashes_for_path("c", "/policy.pdf", current_hash="v2") == ["v1"]
    m.mark_superseded("c", "v1")
    assert m.indexed_hashes_for_path("c", "/policy.pdf", current_hash="v2") == []

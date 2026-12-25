"""Unicode Devanagari pages are read by pdftotext or pypdfium2, never by pypdf."""

import shutil
import sys
from pathlib import Path

import pytest

from lipi import cli, pdf_backends
from lipi.extractor import extract_unicode_text

TEMP = Path(__file__).resolve().parent.parent / "temp"
UNICODE_PDF = str(TEMP / "ihkr101.pdf")
LEGACY_PDF = str(TEMP / "jhkr102.pdf")
ENGLISH_PDF = str(TEMP / "iebe101.pdf")

needs_pdftotext = pytest.mark.skipif(not shutil.which("pdftotext"), reason="needs pdftotext")


@pytest.fixture
def no_pdftotext(monkeypatch):
    monkeypatch.setattr(pdf_backends.shutil, "which", lambda name: None)


@pytest.fixture
def no_pypdfium2(monkeypatch):
    monkeypatch.setitem(sys.modules, "pypdfium2", None)


@needs_pdftotext
def test_pdftotext_is_the_first_choice():
    result = extract_unicode_text(UNICODE_PDF, page_range=(2, 3))
    assert result["backend"] == "pdftotext"
    assert list(result["pages"]) == [2, 3]
    assert all(result["pages"].values())


def test_pypdfium2_is_the_fallback(no_pdftotext):
    pytest.importorskip("pypdfium2")
    result = extract_unicode_text(UNICODE_PDF, page_range=(2, 3))
    assert result["backend"] == "pypdfium2"
    assert "error" not in result
    assert all(result["pages"].values())


@needs_pdftotext
def test_both_backends_read_the_same_page():
    pytest.importorskip("pypdfium2")
    first, second = (
        set(pdf_backends.read_pages(UNICODE_PDF, 2, 2, name)[1][2].split())
        for name in ("pdftotext", "pypdfium2")
    )
    assert len(first & second) > 0.5 * len(first)


def test_without_a_backend_there_is_an_error_and_no_garbled_text(no_pdftotext, no_pypdfium2):
    result = extract_unicode_text(UNICODE_PDF, page_range=(1, 1))
    assert "lipi-aparsoft[pdfium]" in result["error"]
    assert "pdftotext" in result["error"]
    assert result["pages"] == {}
    assert result["full_text"] == ""


def test_a_named_backend_does_not_fall_back(no_pdftotext):
    result = extract_unicode_text(UNICODE_PDF, page_range=(1, 1), unicode_backend="pdftotext")
    assert "pdftotext is not installed" in result["error"]


def test_unknown_backend_is_refused():
    result = extract_unicode_text(UNICODE_PDF, page_range=(1, 1), unicode_backend="other")
    assert "unicode_backend must be one of" in result["error"]


@pytest.mark.parametrize("pdf", [LEGACY_PDF, ENGLISH_PDF])
def test_other_pdfs_need_no_backend(pdf, no_pdftotext, no_pypdfium2):
    result = extract_unicode_text(pdf, page_range=(1, 1))
    assert "error" not in result
    assert result["backend"] == "pypdf"
    assert result["full_text"]


def test_english_pdf_stays_english():
    text = extract_unicode_text(ENGLISH_PDF, page_range=(1, 1))["full_text"]
    assert "Complete the given word web." in text
    assert "Which language(s) do your grandparents" in text


@needs_pdftotext
def test_failed_pdftotext_gives_its_reason(tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf")
    with pytest.raises(pdf_backends.PdfBackendError, match="pdftotext failed"):
        pdf_backends.read_pages(str(broken), 1, 1, "pdftotext")


@needs_pdftotext
def test_file_name_that_looks_like_an_option(tmp_path, monkeypatch):
    shutil.copy(UNICODE_PDF, tmp_path / "-raw.pdf")
    monkeypatch.chdir(tmp_path)
    assert pdf_backends.read_pages("-raw.pdf", 1, 1, "pdftotext")[1][1].strip()


def test_has_unicode_devanagari():
    assert pdf_backends.has_unicode_devanagari("यह एक किताब का पन्ना है")
    assert not pdf_backends.has_unicode_devanagari("eSa Ldwy tkrk gw¡")
    assert not pdf_backends.has_unicode_devanagari("English text " * 50 + "हिंदी की किताब")


def test_second_stage_repairs_and_reports():
    pytest.importorskip("pypdfium2")
    before = extract_unicode_text(UNICODE_PDF, unicode_backend="pypdfium2")
    after = extract_unicode_text(
        UNICODE_PDF, unicode_backend="pypdfium2", second_stage="lexicon"
    )
    stats = after["correction_stats"]
    assert stats["corrected_tokens"] > 0
    assert stats["unresolved_tokens"] == sum(row["count"] for row in stats["unresolved"])
    assert before["full_text"] != after["full_text"]


def test_cli_option(no_pdftotext, capsys, monkeypatch):
    argv = ["lipi", "extract", UNICODE_PDF, "--page-range", "1-1"]
    monkeypatch.setattr(sys, "argv", [*argv, "--unicode-backend", "pdftotext"])
    with pytest.raises(SystemExit):
        cli.main()
    assert "pdftotext is not installed" in capsys.readouterr().err

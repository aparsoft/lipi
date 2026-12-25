"""Focused tests for the Flask extraction comparison response."""

import io
import shutil
from pathlib import Path

import pytest

pytest.importorskip("flask")

from web.flask_app import app


ROOT = Path(__file__).resolve().parent.parent


def _post_extract(pdf_name: str):
    pdf_path = ROOT / "temp" / pdf_name
    with app.test_client() as client, pdf_path.open("rb") as handle:
        response = client.post(
            "/extract_pdf_text",
            data={
                "pdf_file": (io.BytesIO(handle.read()), pdf_name),
                "font_type": "auto",
                "correct_encoding": "true",
                "page_range": "1-1",
            },
            content_type="multipart/form-data",
        )
    return response


def test_extract_pdf_text_exposes_raw_vs_corrected_for_legacy_pdf():
    response = _post_extract("jhkr102.pdf")
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["success"] is True
    assert payload["has_encoding_issues"] is True
    assert payload["raw_equals_corrected"] is False
    assert payload["conversion_applied"] is True
    assert "pypdf" in payload["extraction_summary"]
    assert "lipi-aparsoft" in payload["extraction_summary"]


@pytest.mark.skipif(
    not shutil.which("pdftotext"), reason="pypdfium2 reads this page without the damage"
)
def test_extract_pdf_text_explains_unchanged_output_for_nonlegacy_pdf():
    response = _post_extract("ihkr101.pdf")
    payload = response.get_json()

    assert response.status_code == 200
    assert payload["success"] is True
    assert payload["has_encoding_issues"] is True
    assert payload["raw_equals_corrected"] is False
    assert payload["conversion_applied"] is True
    assert payload["legacy_conversion_applied"] is False
    assert payload["scrambled_cleanup_applied"] is True
    assert "scrambled" in payload["extraction_summary"]
    assert "pdftotext" in payload["extraction_summary"]


def test_extract_pdf_text_says_when_no_unicode_reader_is_installed(monkeypatch):
    from lipi import pdf_backends

    def no_reader(*args):
        raise pdf_backends.PdfBackendError("not installed")

    monkeypatch.setattr(pdf_backends, "_read_pdftotext", no_reader)
    monkeypatch.setattr(pdf_backends, "_read_pypdfium2", no_reader)
    payload = _post_extract("ihkr101.pdf").get_json()

    assert payload["success"] is False
    assert "lipi-aparsoft[pdfium]" in payload["message"]


def test_extract_pdf_text_suppresses_legacy_story_for_english_chunks(monkeypatch):
    english_text = (
        "I Complete the given word web. Read the questions given below and share your "
        "answers with your classmates and teacher."
    )

    def fake_extract_unicode_text(file_path, page_range=None, font_type="auto", post_process=True):
        if font_type == "none" and post_process is False:
            return {
                "full_text": english_text,
                "total_pages": 1,
                "has_encoding_issues": False,
                "detected_font_type": "unknown",
            }

        return {
            "full_text": "एडस फेक कन्वर्जन",
            "total_pages": 1,
            "has_encoding_issues": True,
            "detected_font_type": "krutidev",
        }

    monkeypatch.setattr("web.flask_app.extract_unicode_text", fake_extract_unicode_text)

    with app.test_client() as client:
        response = client.post(
            "/extract_pdf_text",
            data={
                "pdf_file": (io.BytesIO(b"%PDF-1.4\n%fake\n"), "english.pdf"),
                "font_type": "auto",
                "correct_encoding": "true",
                "page_range": "1-1",
            },
            content_type="multipart/form-data",
        )

    payload = response.get_json()

    assert response.status_code == 200
    assert payload["success"] is True
    assert payload["latin_text_detected"] is True
    assert payload["display_mode"] == "raw_only"
    assert payload["has_encoding_issues"] is False
    assert payload["raw_equals_corrected"] is True
    assert payload["conversion_applied"] is False
    assert payload["corrected_text"] == english_text
    assert "English / Latin text detected" in payload["extraction_summary"]

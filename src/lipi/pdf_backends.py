"""Readers for PDF pages whose text is already Unicode Devanagari.

pypdf returns such pages garbled (``सटललकू जी`` for ``टिल्लू जी``), so they are read by:

1. ``pdftotext -raw`` (poppler-utils), when it is installed. It is a separate GPL
   program that lipi runs; no part of it is shipped with lipi.
2. ``pypdfium2`` (Apache-2.0 / BSD-3-Clause): ``pip install "lipi-aparsoft[pdfium]"``.

Neither one removes the letters that some PDFs repeat; ``lipi.repair`` does that.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from typing import Dict, Tuple

logger = logging.getLogger(__name__)

BACKENDS = ("auto", "pdftotext", "pypdfium2")
_TIMEOUT_SECONDS = 300
_DEVANAGARI_RE = re.compile("[\u0900-\u097f]")
_LETTER_RE = re.compile(r"[^\W\d_]")


class PdfBackendError(RuntimeError):
    """No usable reader for a Unicode Devanagari PDF."""


def has_unicode_devanagari(text: str) -> bool:
    """True when a page holds more than a stray Devanagari letter or two."""
    devanagari = len(_DEVANAGARI_RE.findall(text))
    return devanagari >= 10 and devanagari >= 0.05 * len(_LETTER_RE.findall(text))


def read_pages(
    pdf_path: str, first: int, last: int, backend: str = "auto"
) -> Tuple[str, Dict[int, str]]:
    """Read pages *first*..*last* (1-indexed). Returns ``(backend used, {page: text})``."""
    if backend not in BACKENDS:
        raise ValueError(f"unicode_backend must be one of: {', '.join(BACKENDS)}")

    problems = []
    readers = {"pdftotext": _read_pdftotext, "pypdfium2": _read_pypdfium2}
    for name in readers if backend == "auto" else (backend,):
        try:
            return name, readers[name](pdf_path, first, last)
        except PdfBackendError as exc:
            logger.info("%s", exc)
            problems.append(str(exc))
    raise PdfBackendError(
        "This PDF has Unicode Devanagari text, which pypdf garbles. Install poppler-utils "
        '(pdftotext) or run: pip install "lipi-aparsoft[pdfium]". ' + " ".join(problems)
    )


def _read_pdftotext(pdf_path: str, first: int, last: int) -> Dict[int, str]:
    program = shutil.which("pdftotext")
    if not program:
        raise PdfBackendError("pdftotext is not installed.")
    command = [program, "-raw", "-enc", "UTF-8", "-f", str(first), "-l", str(last)]
    try:
        done = subprocess.run(
            [*command, os.path.abspath(pdf_path), "-"],
            capture_output=True,
            timeout=_TIMEOUT_SECONDS,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        reason = exc.stderr.decode("utf-8", "replace").strip()
        raise PdfBackendError(f"pdftotext failed: {reason}") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PdfBackendError(f"pdftotext failed: {exc}") from exc
    # pdftotext ends every page with a form feed.
    pages = done.stdout.decode("utf-8", "replace").split("\f")
    count = last - first + 1
    if len(pages) < count:
        raise PdfBackendError(f"pdftotext returned {len(pages)} of {count} pages.")
    return {first + index: pages[index] for index in range(count)}


def _read_pypdfium2(pdf_path: str, first: int, last: int) -> Dict[int, str]:
    try:
        import pypdfium2
    except ImportError as exc:
        raise PdfBackendError("pypdfium2 is not installed.") from exc
    try:
        document = pypdfium2.PdfDocument(pdf_path)
    except pypdfium2.PdfiumError as exc:
        raise PdfBackendError(f"pypdfium2 failed: {exc}") from exc
    try:
        pages = {}
        for number in range(first, last + 1):
            text = document[number - 1].get_textpage().get_text_range()
            pages[number] = text.replace("\r\n", "\n")
        return pages
    finally:
        document.close()

"""Legacy converters leave links, addresses and English words alone."""

import pytest

from lipi.preprocessor import HindiPreprocessor

FONTS = ["krutidev", "chanakya", "auto"]
LATIN = [
    "https://example.com/a/b?c=1&d=2",
    "http://www.example.org",
    "www.example.nic.in",
    "example.com",
    "someone@example.com",
    "first.last+tag@mail.example.co.in",
    "Read the book in the house.",
    "What do you do at school?",
    "Reprint 2026-27",
    "chapter1.pdf",
]


@pytest.mark.parametrize("font", FONTS)
@pytest.mark.parametrize("text", LATIN)
def test_latin_text_is_unchanged(font, text):
    assert HindiPreprocessor.convert(text, font_type=font) == text


@pytest.mark.parametrize("latin", LATIN[:6] + ["website", "Class 5"])
def test_latin_text_inside_krutidev(latin):
    converted = HindiPreprocessor.convert(f"iqLrd {latin} ij", font_type="krutidev")
    assert converted == f"पुस्तक {latin} पर"


def test_full_stop_after_a_link_is_converted_as_usual():
    text = HindiPreprocessor.convert("iqLrd www.example.com ij A", font_type="krutidev")
    assert text == "पुस्तक www.example.com पर ।"


def test_krutidev_words_that_look_english_stay_hindi():
    assert HindiPreprocessor.convert("jke us dgk", font_type="krutidev") == "राम ने कहा"
    assert HindiPreprocessor.convert("us in the house", font_type="krutidev") == "us in the house"


def test_krutidev_sign_before_an_english_looking_piece():
    # > is झ in KrutiDev, so ">we" is one Hindi word, not "we".
    assert HindiPreprocessor.convert("lHkh >we jgs", font_type="krutidev") == "सभी झूम रहे"


def test_hindi_word_inside_an_english_line():
    text = HindiPreprocessor.convert("Read the word iqLrd aloud", font_type="krutidev")
    assert text == "Read the word पुस्तक aloud"


def test_mostly_english_page_keeps_rare_words():
    page = "Look at the pictures of persons engaged in this work.\nWhich languages do they speak?"
    assert HindiPreprocessor.convert(page, font_type="krutidev") == page

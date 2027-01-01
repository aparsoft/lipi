"""Words that PDF engines damage, and real words that look damaged.

The rows are single words from textbook chapters, checked against the printed page.
"""

import pytest

from lipi import clean_extracted_text
from lipi.candidates import correct_text
from lipi.wordlist import default_words

REPAIR = [
    ("स्वावामी", "स्वामी"),
    ("रास्तेते", "रास्ते"),
    ("बस्ताता", "बस्ता"),
    ("रास्ताता", "रास्ता"),
    ("अच्छेछे", "अच्छे"),
    ("रस्सीसी", "रस्सी"),
    ("तुम्हाहारी", "तुम्हारी"),
    ("सम्मेमेलन", "सम्मेलन"),
    ("अध्यायापक", "अध्यापक"),
    ("विश्वावास", "विश्वास"),
    ("रसगुल्लाला", "रसगुल्ला"),
    ("क्ययों", "क्यों"),
    ("ययह", "यह"),
    ("ययाद", "याद"),
    ("ममास्टर", "मास्टर"),
    ("दियया", "दिया"),
    ("तैययार", "तैयार"),
    ("हहै", "है"),
    ("कल्पपना", "कल्पना"),
    ("जन््मम", "जन्म"),
    ("पुन््ननाालाल", "पुन्नालाल"),
    ("लििखए", "लिखिए"),
    ("चिि ड़याँ", "चिड़ियाँ"),
    ("चिड़ििया", "चिड़िया"),
    ("प्र श्न", "प्रश्न"),
    ("प्रश् ननों", "प्रश्नों"),
]
KEEP = """
    प्र चित्र कक्षा उसे उससे राम मदन याद योग काका दादा मामा चाचा नाना पापा लाला महत्त्व
    पच्छिमी रुककर समझ हमला जानना बनने ममता अध्ययन गगन तत्व पूक्कलम पत्ता गद्दी सत्तर बच्चा
""".split()


def _clean(mode, text, **kwargs):
    return clean_extracted_text(text, correction_mode=mode, **kwargs)["cleaned_text"]


@pytest.mark.parametrize("mode", ["safe", "aggressive"])
@pytest.mark.parametrize("damaged, page", REPAIR)
def test_repairs(mode, damaged, page):
    assert _clean(mode, damaged) == page


@pytest.mark.parametrize("damaged, page", [row for row in REPAIR if " " not in row[0]])
def test_candidates_repair(damaged, page):
    assert correct_text(damaged)[0] == page


@pytest.mark.parametrize("mode", ["none", "safe", "aggressive"])
@pytest.mark.parametrize("word", KEEP)
def test_keeps(mode, word):
    assert _clean(mode, word) == word


@pytest.mark.parametrize("word", KEEP)
def test_candidates_keep(word):
    assert correct_text(word)[0] == word


@pytest.mark.parametrize("mode", ["safe", "aggressive"])
def test_repairs_inside_a_sentence(mode):
    damaged = " ".join(row[0] for row in REPAIR) + "।"
    page = " ".join(row[1] for row in REPAIR) + "।"
    assert _clean(mode, damaged) == page


def test_word_not_in_the_list_is_reported_then_repaired_with_a_user_list(tmp_path):
    damaged = "चिन््नीनी"
    result = clean_extracted_text(damaged)
    assert result["cleaned_text"] == damaged
    assert [row["word"] for row in result["correction_stats"]["unresolved"]] == [damaged]

    names = tmp_path / "names.txt"
    names.write_text("चिन्नी", encoding="utf-8")
    assert _clean("safe", damaged, lexicon_path=str(names)) == "चिन्नी"


@pytest.mark.parametrize("separator", ["\n", " "])
@pytest.mark.parametrize("mode", ["none", "safe", "aggressive"])
def test_no_known_word_is_ever_changed(mode, separator):
    words = sorted(default_words())
    cleaned = _clean(mode, separator.join(words), font_type="unknown").split(separator)
    assert [pair for pair in zip(words, cleaned) if pair[0] != pair[1]] == []
    assert len(cleaned) == len(words)


def test_candidates_never_change_a_known_word():
    text = "\n".join(sorted(default_words()))
    assert correct_text(text)[0] == text

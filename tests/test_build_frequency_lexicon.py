"""tools/build_frequency_lexicon.py: a wrong entry would protect a damaged word."""

import importlib.util
from collections import Counter
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parent.parent / "tools" / "build_frequency_lexicon.py"
spec = importlib.util.spec_from_file_location("build_frequency_lexicon", PATH)
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def test_clean_drops_typos_and_pieces_but_keeps_real_words():
    counter = Counter(
        {"का": 1_000_000, "कका": 15, "प्रश्": 40, "ाम": 90, "अर्थात्": 50, "गगरी": 7, "गरी": 600}
    )
    assert set(builder.clean_counter(counter)) == {"का", "अर्थात्", "गगरी", "गरी"}


def test_clean_drops_words_with_a_sign_in_the_wrong_place():
    right = {"गति": 8000, "पुलिस": 9000, "सार्वजनिक": 9000, "हिरण": 700, "कर्म": 900}
    typos = {"गित": 5, "पुलसि": 8, "सावर्जनिक": 146}
    real = {"हरिण": 14}
    kept = builder.clean_counter(Counter({**right, **typos, **real}))
    assert set(kept) == {*right, *real}


def test_command_line(tmp_path):
    corpus, output = tmp_path / "corpus.txt", tmp_path / "freq.txt"
    corpus.write_text("राम राम राम कमल कमल ाम ाम ाम", encoding="utf-8")
    args = [str(corpus), "-o", str(output), "--min-count", "2", "--clean"]
    assert builder.main(args) == 0
    assert output.read_text(encoding="utf-8") == "राम 3\nकमल 2\n"


def test_a_url_needs_a_size_limit(tmp_path):
    with pytest.raises(SystemExit):
        builder.main(["https://example.com/hi.txt", "-o", str(tmp_path / "freq.txt")])

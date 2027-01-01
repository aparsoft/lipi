"""Letters that are there twice: which ones go, which stay, and what is only suggested.

The words are from the test of 285 stored school chapters on 1 January 2027.
"""

import pytest

from lipi import clean_extracted_text, extractor
from lipi.candidates import correct_text
from lipi.correction import HindiLexiconCorrector
from lipi.repair import find_repairs, is_damaged_text, repair_text, single_repairs, suggest_form
from lipi.symspell_corrector import SymSpellHindiCorrector
from lipi.wordlist import default_words, is_blocked, is_known

MODES = ("safe", "aggressive")
SENTENCE = "यह {} है और वह अच्छा काम करता है।"
# Three different words with certain damage: the sign that a text is damaged.
DAMAGED = "स्वावामी रास्तेते अच्छेछे "


def clean(text, mode="safe", **kwargs):
    return clean_extracted_text(text, correction_mode=mode, **kwargs)["cleaned_text"]


def rows(text, mode="safe"):
    stats = clean_extracted_text(text, correction_mode=mode)["correction_stats"]
    return {row["word"]: row for row in stats["unresolved"]}


HALF_TWICE = [
    ("प्रश्न्न", "प्रश्न"),
    ("प्रश्न्नों", "प्रश्नों"),
    ("शब्द्द", "शब्द"),
    ("शब्द्दों", "शब्दों"),
    ("भिन्न्न", "भिन्न"),
    ("विभिन्न्न", "विभिन्न"),
    ("बल्ब्ब", "बल्ब"),
    ("रिक्त्त", "रिक्त"),
    ("पदार्थ्थों", "पदार्थों"),
    ("स्वास्थ्थ्य", "स्वास्थ्य"),
    ("पुस्त्तकालय", "पुस्तकालय"),
    ("राष्ट्र्राध्यक्ष", "राष्ट्राध्यक्ष"),
    ("पृष्ठ्ठभूमि", "पृष्ठभूमि"),
    ("कल्प्पना", "कल्पना"),
    ("उपपयुक्त्त", "उपयुक्त"),
    ("उज्ज्व्वल", "उज्ज्वल"),
    ("लक्ष्य्य", "लक्ष्य"),
]

NEW_WORDS = [
    ("मुस्काकाते", "मुस्काते"),
    ("मुस्काकाना", "मुस्काना"),
    ("मुस्काकाएँ", "मुस्काएँ"),
    ("धक्कीकी", "धक्की"),
    ("छुप्पपम", "छुप्पम"),
    ("फुग्गागा", "फुग्गा"),
    ("फुग्गेगे", "फुग्गे"),
    ("त्यायागो", "त्यागो"),
    ("रग्घूघू", "रग्घू"),
    ("रक्खोखो", "रक्खो"),
    ("चक्खोखो", "चक्खो"),
    ("धन्नुनु", "धन्नु"),
    ("ब्यायाई", "ब्याई"),
    ("मस्तानेे", "मस्ताने"),
    ("अज्जीजी", "अज्जी"),
    ("अयोध्यायासिंह", "अयोध्यासिंह"),
    ("पुन्नानालाल", "पुन्नालाल"),
    ("महाविष्णुु", "महाविष्णु"),
    ("वेण्ण्ण", "वेण्ण"),
    ("चॆल्लॆलॆलु", "चॆल्लॆलु"),
    ("कोसियुस्कोको", "कोसियुस्को"),
    ("पोन्नीनी", "पोन्नी"),
    ("चित्तप्पापा", "चित्तप्पा"),
    ("अच्चम्मामा", "अच्चम्मा"),
    ("कदलक्काका", "कदलक्का"),
    ("एरोम्बाबा", "एरोम्बा"),
    ("श्यायामपट्", "श्यामपट्"),
    ("व्यायासमु", "व्यासमु"),
    ("उपन्यायासम्", "उपन्यासम्"),
    ("वासस्थाथान", "वासस्थान"),
    ("क्लोलोय", "क्लोय"),
    ("फैक्टोटो", "फैक्टो"),
    ("त्रिज्यायाओं", "त्रिज्याओं"),
    ("शुद्धगतििक", "शुद्धगतिक"),
    ("नाइडेेरिया", "नाइडेरिया"),
]

# In a clean text these stay. ठठी is छठी, टटा टंटा, डिडियन इंडियन and टिककी टिक्की on the page.
STAY = "नैनन पूनन आइसस सीएएससी ससूक्ष्म ठठी टटा डिडियन टिककी टिककिया".split()


@pytest.mark.parametrize("mode", MODES)
class TestRepaired:
    @pytest.mark.parametrize("damaged, right", HALF_TWICE + NEW_WORDS)
    def test_in_a_clean_sentence(self, damaged, right, mode):
        assert clean(SENTENCE.format(damaged), mode) == SENTENCE.format(right)

    @pytest.mark.parametrize("damaged, right", [("कांग्र्रेस", "कांग्रेस"), ("राष्ट्र्रीय", "राष्ट्रीय")])
    def test_a_typo_of_the_web_list_does_not_count_as_a_word(self, damaged, right, mode):
        assert not is_known(damaged, default_words())
        assert clean(damaged, mode) == right


@pytest.mark.parametrize("mode", MODES)
class TestHalfLetterThatIsSpelling:
    @pytest.mark.parametrize(
        "word", "कर्त्तव्य वर्त्तमान धर्म्म कार्य्य पूर्व्व महत्त्व तत्त्व उज्ज्वल आद्र्रता".split()
    )
    def test_stays(self, word, mode):
        assert clean(DAMAGED + word, mode).split()[-1] == word

    def test_after_r_nothing_is_offered(self, mode):
        assert "धर्म" not in single_repairs("धर्म्म")


@pytest.mark.parametrize("mode", MODES)
class TestPlainLetterTwice:
    @pytest.mark.parametrize("word", STAY)
    def test_stays_in_a_clean_text(self, word, mode):
        assert clean(word, mode) == word
        assert clean(SENTENCE.format(word), mode) == SENTENCE.format(word)

    def test_is_reported_with_the_known_word(self, mode):
        assert rows("नैनन", mode)["नैनन"]["options"] == ["नैन"]

    @pytest.mark.parametrize("word", ["ठठी", "टटा"])
    def test_two_letter_word_stays_in_a_damaged_text_too(self, word, mode):
        assert clean(DAMAGED + word, mode).split()[-1] == word

    @pytest.mark.parametrize(
        "damaged, right",
        [
            ("ययाद", "याद"),  # a common word
            ("शब्दद", "शब्द"),  # after a half letter
            ("तुम्हहीं", "तुम्हीं"),
            ("समययावधि", "समयावधि"),  # a long word
            ("परिमेयय", "परिमेय"),  # य never repeats
            ("ठठप्पापा", "ठप्पा"),  # the word has certain damage too
        ],
    )
    def test_goes_in_any_text(self, damaged, right, mode):
        assert clean(damaged, mode) == right

    @pytest.mark.parametrize("damaged, right", [("निककुंज", "निकुंज"), ("ककावेरी", "कावेरी")])
    def test_rare_result_needs_a_damaged_text(self, damaged, right, mode):
        assert clean(damaged, mode) == damaged
        assert clean(DAMAGED + damaged, mode).split()[-1] == right


class TestDamagedText:
    def test_three_different_words(self):
        words = default_words()
        assert is_damaged_text(DAMAGED, words)
        assert not is_damaged_text("स्वावामी रास्तेते " * 5, words)
        assert not is_damaged_text(" ".join(STAY), words)

    def test_the_caller_can_say_so(self):
        words = default_words()
        assert repair_text("निककुंज", words)[0] == "निककुंज"
        assert repair_text("निककुंज", words, damaged_text=True)[0] == "निकुंज"
        assert repair_text(DAMAGED + "निककुंज", words, damaged_text=False)[0].endswith("निककुंज")

    def test_users_own_word_needs_nothing_more(self):
        assert find_repairs("पूननम", default_words() | {"पूनम"}) == ("पूनम",)
        assert find_repairs("झझब", {"झब"}) == ("झब",)

    def test_a_pdf_is_judged_as_a_whole(self, monkeypatch, tmp_path):
        from pypdf import PdfWriter

        path = tmp_path / "two.pdf"
        writer = PdfWriter()
        writer.add_blank_page(100, 100)
        writer.add_blank_page(100, 100)
        writer.write(str(path))
        seen = []
        original = HindiLexiconCorrector.correct_text

        def spy(self, text, *args, **kwargs):
            seen.append(kwargs["damaged_text"])
            return original(self, text, *args, **kwargs)

        filler = "राम घर जाता है और काम करता है। " * 5
        pages = {1: filler + DAMAGED, 2: filler + "निककुंज"}
        monkeypatch.setattr(extractor, "has_unicode_devanagari", lambda text: True)
        monkeypatch.setattr(extractor, "read_pages", lambda *args: ("pdftotext", pages))
        monkeypatch.setattr(HindiLexiconCorrector, "correct_text", spy)
        result = extractor.extract_unicode_text(str(path), second_stage="lexicon")
        assert result["pages"][2].endswith("निकुंज")
        assert seen == [True, True]


class TestSuggestion:
    @pytest.mark.parametrize(
        "damaged, form",
        [
            ("चिन्नीनी", "चिन्नी"),
            ("झुन्नूनू", "झुन्नू"),
            ("झुन्नोंों", "झुन्नों"),
        ],
    )
    def test_word_that_is_not_in_the_list(self, damaged, form):
        assert not is_known(form, default_words())
        assert suggest_form(damaged) == form

    @pytest.mark.parametrize("mode", MODES)
    def test_is_reported_and_the_text_stays(self, mode):
        assert clean("चिन्नीनी", mode) == "चिन्नीनी"
        assert rows("चिन्नीनी", mode) == {
            "चिन्नीनी": {"word": "चिन्नीनी", "count": 1, "options": [], "suggestion": "चिन्नी"}
        }

    @pytest.mark.parametrize(
        "word",
        # Right words, a plain letter twice, a ि with two readings, and a lost letter.
        "न्यायाध्यक्षों व्यायामशालाओं महास्नानागार द्विविमीय कर्त्तव्यों नैनन गतििक रिपोर\ufffdट".split(),
    )
    def test_open_cases_have_none(self, word):
        assert suggest_form(word) is None


class TestAggressive:
    @pytest.mark.parametrize(
        "word", "प्ररोह चिक्कियों सत्ययुग कोरिंगा लिंड गिट्टे बिंध जरण पतिंगा सिंजू जघन".split()
    )
    def test_word_without_impossible_spelling_stays(self, word):
        assert clean(SENTENCE.format(word), "aggressive") == SENTENCE.format(word)

    def test_no_fuzzy_guess_when_the_repeat_is_certain(self):
        assert clean("चिन्नीनीी", "aggressive") == "चिन्नीनीी"

    def test_impossible_spelling_is_still_repaired(self):
        assert clean("रसोिए", "aggressive") == "रसोइए"

    def test_converted_legacy_text_keeps_the_wider_repairs(self):
        corrector = HindiLexiconCorrector(lexicon_words={"यह"}, max_distance=0)
        assert corrector.correct_text("यिह", min_token_length=1)["text"] == "यह"


class TestBlockedWords:
    def test_other_spellings_count(self):
        assert is_blocked("लंड") and is_blocked("लण्ड")
        assert not any(map(is_blocked, "लिंड लंदन ब्रांड युगांडा गांडीव चूना अरंडी लड्डू".split()))

    @pytest.mark.parametrize("mode", MODES)
    def test_no_mode_makes_one(self, mode):
        assert clean("लंंड", mode) == "लंंड"
        assert rows("लंंड", mode)["लंंड"]["suggestion"] is None

    def test_other_correctors_do_not_make_one(self):
        assert find_repairs("लंंड", default_words()) == ()
        assert correct_text("लंंड")[0] == "लंंड"
        assert HindiLexiconCorrector().correct_text("लिंंड")["text"] == "लिंंड"

    def test_symspell_does_not_make_one(self):
        pytest.importorskip("symspellpy")
        corrector = SymSpellHindiCorrector()
        corrector.add_lexicon_words(["लंड"], default_count=1000)
        assert corrector.correct("लिंड")[0] == "लिंड"

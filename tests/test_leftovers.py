"""Damage beside a word: repeated pieces, lost-letter symbols, split vowel signs."""

import pytest

from lipi import clean_extracted_text
from lipi.candidates import correct_text
from lipi.correction import build_contextual_lexicon
from lipi.preprocessor import HindiPreprocessor
from lipi.repair import find_repairs, repair_text
from lipi.symspell_corrector import SymSpellHindiCorrector
from lipi.wordlist import default_words, is_known

LOST = "\ufffd"
MODES = ("safe", "aggressive")


def clean(text, mode="safe"):
    return clean_extracted_text(text, correction_mode=mode)["cleaned_text"]


def unresolved(text, mode="safe"):
    rows = clean_extracted_text(text, correction_mode=mode)["correction_stats"]["unresolved"]
    return {row["word"]: row["count"] for row in rows}


@pytest.mark.parametrize("mode", MODES)
class TestRepeatedPiece:
    @pytest.mark.parametrize(
        "damaged, right",
        [
            ("पृथ्वी ी", "पृथ्वी"),
            ("क्या या", "क्या"),
            ("तो ो", "तो"),
            ("शब्द द", "शब्द"),
            ("प्रक्षिप्त त", "प्रक्षिप्त"),
            ("पृथ्वी वी", "पृथ्वी"),
            ("अच्छा छा", "अच्छा"),
            ("वस्तु तु", "वस्तु"),
            ("चित्रों ों", "चित्रों"),
            ("अक्षमताओं ं", "अक्षमताओं"),
            ("क्या-क्या या", "क्या-क्या"),
            ("कक्षाा ा", "कक्षा"),  # the word itself is repaired first
            ("कक्षा ा ा", "कक्षा"),
            ("यह कक्षा ा में है", "यह कक्षा में है"),
            ("आज्ञा ा।", "आज्ञा।"),
        ],
    )
    def test_is_taken_out(self, mode, damaged, right):
        assert clean(damaged, mode) == right

    @pytest.mark.parametrize(
        "text",
        [
            "अनुमान न हो सका",
            "प्रश्न न पूछना पड़े",
            "सही ही है",
            "किस्से से सीखो",
            "गुस्से से कहा",
            "अभी भी",
            "कभी भी",
            "दर्जी जी आए",
            "मसाले ले आओ",
            "व्यवस्था था",
            "आजादी दी",
            "लड़के के पास",
            "भूमिका का नाम",
            "खिड़की की चौड़ाई",
            "अंको को पढ़ो",
            "जितने ने कहा",
            "पेपर पर लिखो",
            "भेजा जा रहा है",
            "संख्या या अक्षर",
            "चढ़ाया या नहीं",
            "उतार-चढ़ाव व मोड़",
            "धोखा खा गया",
            "रस्सी सी लंबी",
            "गुस्सा सा आया",
            "मुर्गा गा रहा है",
            "राम राम",
            "हर हर",
            "अगली गली",
            "महानदी नदी",
        ],
    )
    def test_real_words_stay(self, mode, text):
        assert clean(text, mode) == text
        # Also in a text that is full of this damage.
        damaged = "\nतो ो को ो शब्द द पृथ्वी ी"
        assert clean(text + damaged, mode) == text + "\nतो को शब्द पृथ्वी"

    @pytest.mark.parametrize("text", ["आम म", "आम म  जल ल", "आम म, जल ल, नल ल", "शब्द द अंत त"])
    def test_letter_lists_stay(self, mode, text):
        damaged = "\nतो ो को ो पृथ्वी ी"
        assert clean(text, mode) == text
        assert clean(text + damaged, mode) == text + "\nतो को पृथ्वी"

    @pytest.mark.parametrize("text", ["त् और र के मेल से", "अक्षर र लिखो", "आ की मात्रा ा लगाओ"])
    def test_named_letters_stay(self, mode, text):
        damaged = "\nतो ो को ो पृथ्वी ी"
        assert clean(text + damaged, mode) == text + "\nतो को पृथ्वी"

    @pytest.mark.parametrize("text", ["क्या या कैसे", "क्या या क्यों", "क्या या नहीं"])
    def test_a_real_question_stays(self, mode, text):
        assert clean(text, mode) == text

    def test_a_plain_ending_needs_a_damaged_text(self, mode):
        line = "विद्यालय य में है"
        assert clean(line, mode) == line
        assert clean("तो ो को ो पृथ्वी ी\n" + line, mode).endswith("विद्यालय में है")

    @pytest.mark.parametrize(
        "text", ["पृथ्वी\nी", "शब्द, द", "शब्द (द)", "शब्द म", "टटपूँजिया या", "रेमडिक क"]
    )
    def test_only_beside_a_known_word_and_only_its_own_end(self, mode, text):
        assert not is_known("रेमडिक", default_words())
        assert clean(text, mode).split() == text.split()


def test_repeated_pieces_are_reported_and_keep_the_lines():
    text = "पृथ्वी ी से\nशब्द द को\n"
    out, report = repair_text(text, default_words())
    assert out == "पृथ्वी से\nशब्द को\n"
    assert dict(report.repaired) == {("पृथ्वी ी", "पृथ्वी"): 1, ("शब्द द", "शब्द"): 1}
    assert not report.unresolved


@pytest.mark.parametrize("mode", MODES)
class TestLostLetter:
    @pytest.mark.parametrize(
        "damaged, right",
        [
            ("वि?भाज्य", "विभाज्य"),
            ("कि?", "कि"),
            ("पहुँ?चाना", "पहुँचाना"),
            ("मुं?बई", "मुंबई"),
            ("वि?भि?न्न", "विभिन्न"),
            ("नि?र्धा?रि?त", "निर्धारित"),
            ("चर्चा?", "चर्चा"),  # the र् is there, so nothing is lost
            ("अर्था?त", "अर्थात"),
            ("वर्षाा?", "वर्षा"),
            ("पंक्ति?ि??याँ?", "पंक्तियाँ"),
            ("हिं?ंदी", "हिंदी"),  # and a repeated sign
            ("वि?भाज्‍य‍य", "विभाज्य"),  # and a repeated letter
        ],
    )
    def test_an_extra_symbol_is_removed(self, mode, damaged, right):
        assert clean(damaged.replace("?", LOST), mode) == right

    @pytest.mark.parametrize(
        "damaged",
        [
            "क?ा",  # कक्षा; without the symbol it reads का
            "उ?र",  # उत्तर, not उर
            "प?ी",
            "वृ?",
            "?प",
            "चचा?",
            "ि?म",
            "शु?आती",
            "अनि?यंत्रि",  # not a word without it
        ],
    )
    def test_a_lost_letter_is_left_and_reported(self, mode, damaged):
        damaged = damaged.replace("?", LOST)
        assert clean(damaged, mode) == damaged
        assert unresolved(damaged, mode) == {damaged: 1}

    @pytest.mark.parametrize(
        "damaged, right", [("क?िजए", "क?जिए"), ("अ?रोंों", "अ?रों"), ("क?क्षाा", "क?क्षा")]
    )
    def test_only_impossible_spellings_beside_it_are_repaired(self, mode, damaged, right):
        damaged, right = damaged.replace("?", LOST), right.replace("?", LOST)
        assert clean(damaged, mode) == right
        assert unresolved(damaged, mode) == {right: 1}

    def test_a_symbol_alone_is_reported(self, mode):
        assert clean(f"राम {LOST} है", mode) == f"राम {LOST} है"
        assert unresolved(f"राम {LOST} है", mode) == {LOST: 1}

    def test_latin_text_is_not_touched(self, mode):
        assert clean(f"caf{LOST} राम", mode) == f"caf{LOST} राम"


def test_the_pieces_around_a_lost_letter_are_not_words():
    damaged = f"ययाद{LOST}र"
    assert correct_text(damaged)[0] == damaged
    assert build_contextual_lexicon([f"टमटमिक{LOST}र " * 3]) == set()


def test_symspell_leaves_a_word_with_a_lost_letter():
    pytest.importorskip("symspellpy")
    damaged = f"ययाद{LOST}र"
    assert SymSpellHindiCorrector.from_default_dictionary().correct(damaged)[0] == damaged


class TestSplitSigns:
    @pytest.mark.parametrize(
        "damaged, right",
        [
            ("भाेजन", "भोजन"),
            ("काे", "को"),
            ("कााे", "को"),
            ("छााेटों", "छोटों"),
            ("पौधाें", "पौधों"),
            ("चाैड़ा", "चौड़ा"),
            ("काॅपी", "कॉपी"),
            ("आयाेेजित", "आयोजित"),
        ],
    )
    @pytest.mark.parametrize("mode", ("none",) + MODES)
    def test_two_signs_that_are_one(self, mode, damaged, right):
        assert clean(damaged, mode) == right

    def test_post_process_and_names_outside_the_list(self):
        assert HindiPreprocessor.post_process("भाेजन") == "भोजन"
        assert clean("टाेमिला") == "टोमिला"


class TestThatha:
    @pytest.mark.parametrize("word", ["थाथा", "थाथू", "मिट्टू", "वीथियों", "मंडूकक", "काननपुर"])
    @pytest.mark.parametrize("mode", ("none",) + MODES)
    def test_real_words_stay(self, word, mode):
        text = f"मेरे {word} आए।"
        assert clean(text, mode) == text
        assert correct_text(text)[0] == text
        assert find_repairs(word, default_words()) == ()

    def test_a_damaged_one_is_repaired_to_itself(self):
        assert clean("थाथूू") == "थाथू"

"""The repair rules, on small word lists so that every answer is known."""

import pytest

from lipi.correction import HindiLexiconCorrector, build_contextual_lexicon
from lipi.preprocessor import HindiPreprocessor
from lipi.repair import find_repairs, is_malformed, looks_damaged, repair_text
from lipi.wordlist import default_frequencies, default_words, is_known


@pytest.mark.parametrize(
    "damaged, word",
    [
        ("रााम", "राम"),  # a sign
        ("जन््म", "जन्म"),  # a halant
        ("ययाद", "याद"),  # a consonant
        ("स्वावामी", "स्वामी"),  # a syllable
        ("अध्यायापक", "अध्यापक"),
        ("लििखए", "लिखिए"),  # ि moved to the next consonant
        ("तुतुम्हाहारी", "तुम्हारी"),  # two places
    ],
)
def test_each_kind_of_repair(damaged, word):
    assert find_repairs(damaged, {word}) == (word,)


def test_a_known_word_has_no_repairs():
    assert find_repairs("काका", {"काका", "का"}) == ()


def test_the_fewest_repairs_win():
    # One removal gives दददा, two give ददा: both known, the nearer one is the answer.
    assert find_repairs("ददददा", {"दददा", "ददा"}) == ("दददा",)


def test_two_answers_leave_the_word_and_report_both():
    words = {"सतता", "ससता"}
    damaged = "ससतता"
    text, report = repair_text(damaged, words)
    assert text == damaged
    assert report.repaired_count == 0
    assert report.unresolved_rows() == [
        {"word": damaged, "count": 1, "options": ["सतता", "ससता"], "suggestion": None}
    ]


def test_no_answer_leaves_the_word_and_reports_it():
    text, report = repair_text("टाटाप टाटाप", {"राम"})
    assert text == "टाटाप टाटाप"
    assert dict(report.unresolved) == {"टाटाप": 2}


def test_an_unknown_word_without_damage_is_not_reported():
    text, report = repair_text("कमल", {"राम"})
    assert (text, report.unknown_tokens, dict(report.unresolved)) == ("कमल", 1, {})


def test_a_word_said_twice_is_not_halved_unless_it_is_a_helper_word():
    assert find_repairs("चोंचों", {"चों"}) == ()
    assert find_repairs("हैहै", {"है"}) == ("है",)


@pytest.mark.parametrize(
    "split, words, joined",
    [
        ("प्र श्न", {"प्रश्न"}, "प्रश्न"),
        ("प्रश् ननों", {"प्रश्नों"}, "प्रश्नों"),
        ("संके त", {"संकेत"}, "संकेत"),
        ("चिि ड़याँ", {"चिड़ियाँ"}, "चिड़ियाँ"),
    ],
)
def test_joins_a_split_word(split, words, joined):
    text, report = repair_text(split, words)
    assert text == joined
    assert dict(report.repaired) == {(split, joined): 1}


@pytest.mark.parametrize(
    "text, words",
    [
        ("राम का", {"राम", "का", "रामका"}),  # both pieces are words
        ("प्र\nश्न", {"प्रश्न"}),  # another line
        ("प्र, श्न", {"प्रश्न"}),  # punctuation between
        ("लंक का", {"का", "लंका"}),  # joining would also need a repair
    ],
)
def test_does_not_join(text, words):
    assert repair_text(text, words)[0] == text


def test_text_around_the_words_is_kept():
    assert repair_text("(ययाद) —  “रााम”! 12\n", {"याद", "राम"})[0] == "(याद) —  “राम”! 12\n"


@pytest.mark.parametrize("word", ["ाम", "राेम", "क््या", "मंा", "अा", "म़"])
def test_malformed_spellings(word):
    assert is_malformed(word)


@pytest.mark.parametrize("word", ["राम", "काका", "महत्त्व", "पढ़ना", "ज़मीन", "हूँ", "दुःख"])
def test_real_spellings_are_not_malformed(word):
    assert not is_malformed(word)


def test_looks_damaged():
    assert looks_damaged("ययाद")
    assert not looks_damaged("याद")


class TestDrawnI:
    """Some PDFs store ि in front of its consonant, where it is drawn."""

    @pytest.mark.parametrize(
        "damaged, word",
        [
            ("िलए", "लिए"),
            ("िलिखए", "लिखिए"),
            ("िचिड़या", "चिड़िया"),
            ("पंिक्त", "पंक्ति"),  # over a whole cluster
            ("अध्यािपका", "अध्यापिका"),
            ("अिधक", "अधिक"),
            ("िनम्निलिखत", "निम्नलिखित"),
            ("ढूँिढ़ए", "ढूँढ़िए"),  # over a nukta
            ("िवभिन्न", "विभिन्न"),  # only the first ि is out of place
            ("ि\u200dवषय", "विषय"),
            ("िववााद", "विवाद"),  # and a doubled sign
        ],
    )
    def test_moves_it_behind_the_consonant(self, damaged, word):
        assert find_repairs(damaged, default_words() | {word}) == (word,)
        assert repair_text(damaged, default_words() | {word})[0] == word

    def test_every_entry_point(self):
        from lipi import clean_extracted_text
        from lipi.candidates import correct_text

        for mode in ("none", "safe", "aggressive"):
            result = clean_extracted_text("राम के िलए िकताब", correction_mode=mode)
            assert result["cleaned_text"] == "राम के लिए किताब"
        assert correct_text("राम के िलए िकताब")[0] == "राम के लिए किताब"

    def test_unknown_result_is_left_and_reported(self):
        text, report = repair_text("िटप्पू", {"राम"})
        assert text == "िटप्पू"
        assert dict(report.unresolved) == {"िटप्पू": 1}

    def test_two_readings_are_left(self):
        words = {"विभिन्न", "विभन्नि"}
        text, report = repair_text("िवभिन्न", words)
        assert text == "िवभिन्न"
        assert report.options == {"िवभिन्न": ("विभन्नि", "विभिन्न")}

    def test_a_word_that_only_the_page_shows_to_be_damaged(self):
        # किवता has a consonant before ि, so the word alone proves nothing.
        assert repair_text("किवता", default_words())[0] == "किवता"
        page = "किवता के िलए िकताब िलिखए"
        assert repair_text(page, default_words())[0] == "कविता के लिए किताब लिखिए"

    def test_a_mostly_normal_page_does_not_change_such_words(self):
        page = "िलए िकताब िलिखए किताब लिखिए दिन किवता मिला"
        assert "किवता" in repair_text(page, default_words())[0]


class TestDrawnR:
    """The same PDFs store र् after the letter it is drawn over."""

    @pytest.mark.parametrize(
        "damaged, word",
        [
            ("चचार्", "चर्चा"),
            ("कायर्", "कार्य"),
            ("वषार्", "वर्षा"),
            ("विद्याथीर्", "विद्यार्थी"),
            ("ईष्यार्", "ईर्ष्या"),  # over a whole cluster
            ("सिफ़र्", "सिर्फ़"),  # over a nukta
            ("सवार्िधक", "सर्वाधिक"),  # र् and ि
            ("मूितर्", "मूर्ति"),
            ("िनभर्य", "निर्भय"),
        ],
    )
    def test_moves_it_in_front_of_the_letter(self, damaged, word):
        assert find_repairs(damaged, default_words()) == (word,)
        assert repair_text(damaged, default_words())[0] == word

    def test_every_entry_point(self):
        from lipi import clean_extracted_text
        from lipi.candidates import correct_text

        for mode in ("none", "safe", "aggressive"):
            result = clean_extracted_text("यह चचार् है", correction_mode=mode)
            assert result["cleaned_text"] == "यह चर्चा है"
        assert correct_text("यह चचार् है")[0] == "यह चर्चा है"

    @pytest.mark.parametrize("word", ["पुनर्", "अंतर्", "अन्तर्", "निर्", "दुर्", "चतुर्", "अहर्"])
    def test_word_parts_that_end_in_r_are_left(self, word):
        # The list holds the misspelling पुर्न.
        assert find_repairs(word, default_words() | {"पुर्न"}) == ()
        assert repair_text(f"{word}-निर्माण", default_words())[0] == f"{word}-निर्माण"

    def test_never_puts_it_at_the_start_of_a_word(self):
        assert find_repairs("सर्", {"र्स"}) == ()

    def test_unknown_result_is_left_and_reported(self):
        text, report = repair_text("टप्पार्", {"राम"})
        assert text == "टप्पार्"
        assert dict(report.unresolved) == {"टप्पार्": 1}

    def test_a_word_that_only_the_page_shows_to_be_damaged(self):
        assert repair_text("शीषर्क", default_words())[0] == "शीषर्क"
        page = "चचार् कायर् वषार् शीषर्क"
        assert repair_text(page, default_words())[0] == "चर्चा कार्य वर्षा शीर्षक"

    def test_a_mostly_normal_page_does_not_change_such_words(self):
        page = "चचार् कायर् वषार् शीषर्क चर्चा कार्य वर्षा सर्दी"
        assert "शीषर्क" in repair_text(page, default_words())[0]


class TestWordList:
    def test_is_large_and_clean(self):
        words = default_frequencies()
        assert len(words) > 100_000
        assert not [word for word in words if is_malformed(word)]

    @pytest.mark.parametrize("word", ["शशक", "सममिति", "हरिण", "सखि", "अनंतता", "छानना", "महत्त्व", "अर्थात्"])
    def test_has_real_words_that_repeat_a_letter(self, word):
        assert is_known(word, default_words())

    @pytest.mark.parametrize("word", ["कका", "ययह", "स्वावामी", "गित", "पुलसि", "सावर्जनिक"])
    def test_has_no_damaged_words(self, word):
        assert not is_known(word, default_words())

    def test_other_spellings_of_a_known_word(self):
        assert is_known("क़लम", {"कलम"})
        assert is_known("यात्राएँ", {"यात्राएं"})
        assert is_known("क\u200dलम", {"कलम"})
        assert not is_known("पढना", {"पढ़ना"})  # ढ and ढ़ are different letters


class TestFixedRules:
    """post_process also runs without a lexicon stage; it must spare known words."""

    @pytest.mark.parametrize("word", ["प्र", "निर्ममता", "अध्ययन", "रुककर", "महत्त्व"])
    @pytest.mark.parametrize("legacy", [True, False])
    def test_known_words_stay(self, word, legacy):
        assert HindiPreprocessor.post_process(word, repair_doubled_consonant_imatra=legacy) == word

    def test_a_word_that_ends_in_a_halant_is_not_joined_to_the_next(self):
        assert HindiPreprocessor.post_process("अर्थात् राम") == "अर्थात् राम"


class TestCorrector:
    def test_document_words_do_not_include_damage(self):
        words = build_contextual_lexicon(["ययाद ययाद कमलपुरा कमलपुरा"])
        assert words == {"कमलपुरा"}

    def test_repeated_damage_is_still_repaired_with_bootstrap(self):
        from lipi import clean_extracted_text

        result = clean_extracted_text("अध्यायापक अध्यायापक अध्यायापक", bootstrap_lexicon=True)
        assert result["cleaned_text"] == "अध्यापक अध्यापक अध्यापक"

    def test_repairs_only_never_guesses(self):
        words = {"स्वतंत्रता"}
        damaged = "स्वतंत्रतााे"
        safe = HindiLexiconCorrector(words, max_distance=0, repairs_only=True)
        assert safe.correct_text(damaged)["text"] == damaged

    def test_symspell_keeps_words_of_the_bundled_list(self, tmp_path):
        pytest.importorskip("symspellpy")
        from lipi.symspell_corrector import SymSpellHindiCorrector

        only = tmp_path / "freq.txt"
        only.write_text("समिति 1000\n", encoding="utf-8")
        corrector = SymSpellHindiCorrector.from_default_dictionary(dictionary_path=str(only))
        assert corrector.correct("सममिति")[0] == "सममिति"

"""
Hindi Text Preprocessor
========================
Converts text encoded in legacy Hindi fonts (KrutiDev, Chanakya)
to Unicode Devanagari.

Usage::

    from lipi.preprocessor import HindiPreprocessor

    hp = HindiPreprocessor()
    unicode_text = hp.convert("eSaus gSjku gksdj ns[kk")
    # → "मैंने हैरान होकर देखा"
"""

import re
import logging
from typing import Dict, List, Tuple

from lipi._latin import protected_spans
from lipi.mappings import FONT_MAPPINGS
from lipi.repair import find_repairs, has_drawn_i, has_drawn_r
from lipi.wordlist import default_frequencies, default_words, is_known

logger = logging.getLogger(__name__)

# Regex for i-matra reordering (compiled once)
_IMATRA = "\u093f"  # ि
_IMATRA_ANUSVARA = "\u093f\u0902"  # िं (i-matra + anusvara)
_HALANT = "\u094d"  # ्
_CONS_RANGE = "\u0915-\u0939"  # क–ह
_IMATRA_REORDER_RE = re.compile(
    _IMATRA_ANUSVARA
    + f"((?:[{_CONS_RANGE}]{_HALANT})*[{_CONS_RANGE}])"
    + "|"
    + _IMATRA
    + f"((?:[{_CONS_RANGE}]{_HALANT})*[{_CONS_RANGE}])"
)
_DEVA_TOKEN_CHARS = "\u0900-\u0963\u0970-\u097f"
_DEVA_MARKS = "\u093c\u0901\u0902\u0903\u093e\u093f\u0940\u0941\u0942\u0943\u0947\u0948\u0949\u094b\u094c\u094d"
# A sign that stands alone after a space belongs to the consonant before the space
# ('क े' is 'के'). Attached only to a consonant, never to another sign.
_MARK_SPACING_RE = re.compile(f"([{_CONS_RANGE}\u0958-\u095f])\\s+([{_DEVA_MARKS}])")
_DETACHED_MARK_RE = re.compile(
    f"([{_DEVA_TOKEN_CHARS}]*[{_CONS_RANGE}\u0958-\u095f])\\s+([{_DEVA_MARKS}][{_DEVA_TOKEN_CHARS}]*)"
)
_HALANT_SPACING_RE = re.compile(r"(्)\s+([\u0900-\u097f])")
_DETACHED_AFTER_HALANT_RE = re.compile(f"([{_DEVA_TOKEN_CHARS}]*्)\\s+(?=[{_DEVA_TOKEN_CHARS}])")
_COMMON_WORD_COUNT = 300
_TOKEN_RE = re.compile(f"[{_DEVA_TOKEN_CHARS}]+")
# Two code points that look the same as one letter: अ + ा is आ.
_SPLIT_VOWELS = (("अा", "आ"), ("अो", "ओ"), ("अौ", "औ"), ("अॉ", "ऑ"))
# ... and ा + े is ो. An engine can repeat either sign (छााेटों).
_SPLIT_SIGNS = (
    (re.compile("ा+([ंँ]?)े+"), r"ो\1"),
    (re.compile("ा+([ंँ]?)ै+"), r"ौ\1"),
    (re.compile("ा+([ंँ]?)ॅ+"), r"ॉ\1"),
)
_DUPLICATE_HALANT_RE = re.compile(r"्{2,}")
_HALANT_DUPLICATE_CONSONANT_RE = re.compile(
    rf"्([{_CONS_RANGE}\u0958-\u095f])\1"
)
_DUPLICATE_CONSONANT_I_RE = re.compile(rf"([{_CONS_RANGE}])\1(?=[{_CONS_RANGE}]|[\u0901\u0902\u0903])")
_SHCHA_IMATRA_RE = re.compile(r"श्श्ि")
_NUKTA_BASE_RE = re.compile(r"([डढ])\1़")
_DUPLICATE_AUXILIARY_RE = re.compile(
    rf"(?<![{_DEVA_TOKEN_CHARS}])(है|हूँ|हैं|था|थी|थे)\1(?![{_DEVA_TOKEN_CHARS}])"
)

# ---- Artefacts visible in already-Devanagari but font-corrupted PDFs ----
# Stray SUB (0x1A) control characters from broken CMaps.
_CTRL_SUB_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")
# Zero-width joiner directly between two matras / halant-marks is almost always noise.
_STRAY_ZWJ_RE = re.compile(f"\u200d(?=[{_DEVA_MARKS}])|(?<=[{_DEVA_MARKS}])\u200d")
# Detached matra at start of a token (legitimate Devanagari never begins with a dependent vowel sign).
_LEADING_MATRA_RE = re.compile(rf"(^|\s)([{_DEVA_MARKS}])(?=[{_CONS_RANGE}])")
# Doubled e-matra immediately before anusvara (e.g. 'मेें' → 'में').
_DOUBLE_E_BEFORE_ANUSVARA_RE = re.compile("\u0947\u0947(?=\u0902)")
_DUPLICATE_MARK_CLUSTER_RE = re.compile(r"([ािीुूृेैोौ][ँं])\1+")

_WORD_CORRECTIONS = (
    # -- Remove doubled matras --
    ("ाा", "ा"),
    ("िि", "ि"),
    ("ीी", "ी"),
    ("ुु", "ु"),
    ("ूू", "ू"),
    ("ेे", "े"),
    ("ैै", "ै"),
    ("ोो", "ो"),
    ("ौौ", "ौ"),
    ("ंं", "ं"),
    # -- Walkman-Chanakya905 artifacts --
    ("इएं", "एं"),
    ("आइएं", "आएं"),
    ("\u094d\u093e", "\u093e"),  # ् + ा → ा
)

_NUKTA_I_REPLACEMENTS = {
    "ड": "ड़",
    "ढ": "ढ़",
}


def _reorder_imatra(match: re.Match) -> str:
    """Move ि or िं from before consonant cluster to after it."""
    if match.group(1):
        return match.group(1) + _IMATRA_ANUSVARA
    else:
        return match.group(2) + _IMATRA


def _fix_decomposed_nukta_i(match: re.Match) -> str:
    """Repair decomposed nukta forms where the i-matra is dropped."""
    return _NUKTA_I_REPLACEMENTS[match.group(1)] + _IMATRA


class HindiPreprocessor:
    """
    Convert legacy Hindi font-encoded text to Unicode Devanagari.

    Handles KrutiDev and Chanakya fonts.  Uses longest-match token
    substitution with an i-matra reordering post-pass.
    """

    # Lazy-computed sorted key lists (longest match first).
    _sorted_keys: Dict[str, List[str]] = {}

    @classmethod
    def _get_sorted_keys(cls, font_type: str) -> List[str]:
        if font_type not in cls._sorted_keys:
            mapping = FONT_MAPPINGS.get(font_type, {})
            cls._sorted_keys[font_type] = sorted(
                mapping.keys(), key=len, reverse=True
            )
        return cls._sorted_keys[font_type]

    # ------------------------------------------------------------------ #
    #  Encoding detection                                                 #
    # ------------------------------------------------------------------ #

    @staticmethod
    def detect_encoding(text: str) -> Tuple[bool, str]:
        """
        Heuristically detect legacy Hindi font encoding in *text*.

        Returns ``(has_legacy_encoding, font_type)`` where *font_type* is
        ``"krutidev"``, ``"chanakya"``, or ``"unknown"``.
        """
        if not text:
            return False, "unknown"

        devanagari_count = sum(1 for ch in text if "\u0900" <= ch <= "\u097f")
        devanagari_ratio = devanagari_count / max(len(text), 1)

        # Already mostly Unicode Devanagari — nothing to do.
        if devanagari_ratio > 0.3:
            return False, "unknown"

        # Fingerprint patterns
        krutidev_fps = ["osQ", "kjk", "ykZ", "Fk", "Hk", "/k", "'k"]
        chanakya_fps = ["Aa", "ao", "AO", "\xac", "\xa4"]

        kd_score = sum(text.count(p) for p in krutidev_fps)
        ch_score = sum(text.count(p) for p in chanakya_fps)

        generic_score = sum(
            text.count(p) for p in ["kk", "kh", "kz", "gh", "ph", "ek", "ea", "kj", "dj"]
        )

        has_issues = (kd_score + ch_score + generic_score) > 4 and devanagari_ratio < 0.1
        if not has_issues:
            return False, "unknown"

        return (True, "krutidev") if kd_score >= ch_score else (True, "chanakya")

    # ------------------------------------------------------------------ #
    #  Core conversion                                                    #
    # ------------------------------------------------------------------ #

    @staticmethod
    def convert(text: str, font_type: str = "auto") -> str:
        """
        Convert legacy-font-encoded *text* to Unicode Devanagari.

        URLs, e-mail addresses and English words are left alone. Legacy fonts
        store Hindi as Latin letters, so a few short strings are both (``us`` is
        ``ने`` in KrutiDev); those count as English only between English words.

        Args:
            text:      Raw text (typically from pypdf extraction).
            font_type: ``"krutidev"``, ``"chanakya"``, or ``"auto"``.
        """
        if not text:
            return text

        # Auto-detect font type when not specified
        if font_type == "auto":
            _, detected = HindiPreprocessor.detect_encoding(text)
            font_type = detected if detected != "unknown" else "krutidev"

        def is_hindi(token: str) -> bool:
            # "the" is also जीम in KrutiDev, so a rare reading does not count.
            word = HindiPreprocessor._convert_run(token, font_type)
            return default_frequencies().get(word, 0) >= _COMMON_WORD_COUNT

        parts: list[str] = []
        position = 0
        for start, end in protected_spans(text, is_hindi):
            parts.append(HindiPreprocessor._convert_run(text[position:start], font_type))
            parts.append(text[start:end])
            position = end
        parts.append(HindiPreprocessor._convert_run(text[position:], font_type))
        return "".join(parts)

    @staticmethod
    def _convert_run(text: str, font_type: str) -> str:
        """Convert *text*, all of which is legacy-font text."""
        # Select mapping table
        mapping = FONT_MAPPINGS.get(font_type, FONT_MAPPINGS["krutidev"])
        keys = HindiPreprocessor._get_sorted_keys(font_type)

        # -- Pass 1: Token-by-token substitution --
        result: list[str] = []
        i = 0
        tlen = len(text)
        while i < tlen:
            ch = text[i]

            # Preserve characters already in Devanagari Unicode range
            if "\u0900" <= ch <= "\u097f":
                result.append(ch)
                i += 1
                continue

            # Try longest match at current position
            matched = False
            for key in keys:
                klen = len(key)
                if i + klen <= tlen and text[i : i + klen] == key:
                    result.append(mapping[key])
                    i += klen
                    matched = True
                    break

            if not matched:
                result.append(ch)
                i += 1

        converted = "".join(result)

        # -- Pass 2: Reorder i-matra (ि and िं) --
        # Only needed for KrutiDev (Chanakya doesn't have this issue)
        if font_type in ("krutidev", "walkman_chanakya"):
            converted = _IMATRA_REORDER_RE.sub(_reorder_imatra, converted)

        return converted

    # ------------------------------------------------------------------ #
    #  Post-processing                                                    #
    # ------------------------------------------------------------------ #

    @staticmethod
    def clean_characters(text: str) -> str:
        """Drop control characters and stray joiners; use one code point for आ, ओ, औ, ऑ, ो, ौ, ॉ.

        This changes how text is encoded, never which word it is.
        """
        text = _CTRL_SUB_RE.sub("", text)
        text = _STRAY_ZWJ_RE.sub("", text)
        for pair, letter in _SPLIT_VOWELS:
            text = text.replace(pair, letter)
        for pair_re, sign in _SPLIT_SIGNS:
            text = pair_re.sub(sign, text)
        return text

    @staticmethod
    def post_process(text: str, repair_doubled_consonant_imatra: bool = True) -> str:
        """
        Clean up common artefacts with fixed rules.

        A word in the bundled word list is never changed. For Unicode text prefer
        ``clean_extracted_text``: it changes a word only when the word list
        confirms the result.

        Args:
            text: Devanagari text to clean.
            repair_doubled_consonant_imatra: When True (default), the
                ``CC[CONS|anusvara] -> Cि[...]`` repair runs. This is correct
                for legacy-font extraction (KrutiDev/Chanakya/Walkman) where a
                lost ि-matra surfaces as a doubled consonant. Pass False for
                text that was already Devanagari.
        """
        if not text:
            return text

        words = default_words()

        def attach(match: re.Match) -> str:
            left, right = match.groups()
            if is_known(left, words) and not is_known(left + right, words):
                return match.group(0)
            return left + right

        def attach_after_halant(match: re.Match) -> str:
            # अर्थात् and पश्चात् end in a halant; प्रस् in 'प्रस् तुत' is a piece.
            return match.group(0) if is_known(match.group(1), words) else match.group(1)

        def put_signs_in_place(match: re.Match) -> str:
            # Before the rules below, which would drop the ि of िलए.
            word = match.group(0)
            found = find_repairs(word, words) if has_drawn_i(word) or has_drawn_r(word) else ()
            return found[0] if len(found) == 1 else word

        text = HindiPreprocessor.clean_characters(text)
        text = text.replace("एक़", "एक")
        text = _TOKEN_RE.sub(put_signs_in_place, text)
        text = _DUPLICATE_HALANT_RE.sub("्", text)
        text = _DETACHED_AFTER_HALANT_RE.sub(attach_after_halant, text)
        text = _DETACHED_MARK_RE.sub(attach, text)
        text = _LEADING_MATRA_RE.sub(r"\1", text)

        def clean_word(match: re.Match) -> str:
            word = match.group(0)
            if is_known(word, words):
                return word
            return HindiPreprocessor._apply_word_rules(word, repair_doubled_consonant_imatra)

        return _TOKEN_RE.sub(clean_word, text)

    @staticmethod
    def _apply_word_rules(word: str, repair_doubled_consonant_imatra: bool) -> str:
        """The fixed rules, for one word that is not in the word list."""
        if "िि" in word:
            # The second ि often belongs to the next consonant (लििखए is लिखिए).
            repairs = find_repairs(word, default_words())
            if len(repairs) == 1:
                return repairs[0]
        word = _HALANT_DUPLICATE_CONSONANT_RE.sub(r"्\1", word)
        word = _DOUBLE_E_BEFORE_ANUSVARA_RE.sub("\u0947", word)
        if repair_doubled_consonant_imatra:
            word = _DUPLICATE_CONSONANT_I_RE.sub(r"\1ि", word)
        word = _SHCHA_IMATRA_RE.sub("श्चि", word)
        word = _NUKTA_BASE_RE.sub(_fix_decomposed_nukta_i, word)
        word = _DUPLICATE_AUXILIARY_RE.sub(r"\1", word)
        for pattern, replacement in _WORD_CORRECTIONS:
            word = word.replace(pattern, replacement)
        # Collapse repeated matra+nasal clusters such as 'ांां' -> 'ां'.
        return _DUPLICATE_MARK_CLUSTER_RE.sub(r"\1", word)

    # ------------------------------------------------------------------ #
    #  Convenience aliases                                                #
    # ------------------------------------------------------------------ #

    @staticmethod
    def correct_hindi_text(text: str, font_type: str = "auto") -> str:
        """Convert + post-process in one call."""
        converted = HindiPreprocessor.convert(text, font_type)
        return HindiPreprocessor.post_process(converted)

    @staticmethod
    def get_mapping(font_type: str = "krutidev") -> Dict[str, str]:
        """Return the raw character mapping table for *font_type*."""
        return FONT_MAPPINGS.get(font_type, FONT_MAPPINGS["krutidev"])

    # ------------------------------------------------------------------ #
    #  Devanagari artefact diagnostics                                    #
    # ------------------------------------------------------------------ #

    @staticmethod
    def count_artifacts(text: str) -> Dict[str, int]:
        """
        Count Devanagari corruption artefacts in *text*.

        Useful for PDFs that look like proper Unicode but were extracted
        through a buggy font CMap ("scrambled Devanagari"). Returns a dict
        with per-pattern counts plus a ``total`` key.
        """
        if not text:
            return {
                "control_chars": 0,
                "stray_zwj": 0,
                "leading_matra": 0,
                "detached_mark": 0,
                "halant_space": 0,
                "duplicate_marks": 0,
                "double_e_anusvara": 0,
                "total": 0,
            }

        counts = {
            "control_chars": len(_CTRL_SUB_RE.findall(text)),
            "stray_zwj": len(_STRAY_ZWJ_RE.findall(text)),
            "leading_matra": len(_LEADING_MATRA_RE.findall(text)),
            "detached_mark": len(_MARK_SPACING_RE.findall(text)),
            "halant_space": len(_HALANT_SPACING_RE.findall(text)),
            "duplicate_marks": len(re.findall(r"([ँंः़ािीुूृेैॉोौ्])\1", text)),
            "double_e_anusvara": len(_DOUBLE_E_BEFORE_ANUSVARA_RE.findall(text)),
        }
        counts["total"] = sum(counts.values())
        return counts

    @staticmethod
    def detect_scrambled_devanagari(text: str, threshold: float = 0.01) -> bool:
        """
        True if *text* is mostly Devanagari but shows extraction artefacts.

        Triggered when artefact count per Devanagari character exceeds
        *threshold* (default 1%). These PDFs benefit from ``post_process``
        even though ``detect_encoding`` returns ``unknown``.
        """
        if not text:
            return False
        deva = sum(1 for ch in text if "\u0900" <= ch <= "\u097f")
        if deva < 50 or deva / max(len(text), 1) < 0.3:
            return False
        return HindiPreprocessor.count_artifacts(text)["total"] / deva > threshold

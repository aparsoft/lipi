"""The bundled Hindi word list and the one definition of a "known" word.

Every stage that may change a word asks :func:`is_known` first. A known word is
never changed. Source and licence of the list: ``data/HINDI_FREQ_SOURCE.md``.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from importlib import resources
from typing import Collection, Dict, FrozenSet

from lipi._lexicon import (
    BLOCKED_WORDS,
    BOOK_WORDS,
    DEFAULT_HINDI_LEXICON,
    LIST_TYPOS,
    REPEATED_UNIT_WORDS,
)

FREQ_DICTIONARY = "data/hindi_freq.txt"

_ZERO_WIDTH_RE = re.compile("[\u200b-\u200d\ufeff]")
# Nukta on these letters marks a Persian/English sound. Most Hindi text leaves it
# out, so ज़्यादा and ज्यादा are the same word. ड़ and ढ़ are different letters.
_LOAN_NUKTA_RE = re.compile("([कखगजफ])\u093c")


def normalize_word(word: str) -> str:
    """NFC form without zero-width characters: the form the word list uses."""
    return unicodedata.normalize("NFC", _ZERO_WIDTH_RE.sub("", word))


@lru_cache(maxsize=1)
def default_frequencies() -> Dict[str, int]:
    """``{word: count}`` of the bundled list. Loaded once; do not modify it."""
    text = resources.files("lipi").joinpath(FREQ_DICTIONARY).read_text(encoding="utf-8")
    pairs = (line.split() for line in text.splitlines())
    return {pair[0]: int(pair[1]) for pair in pairs if len(pair) == 2}


@lru_cache(maxsize=1)
def default_words() -> FrozenSet[str]:
    """Every word of the bundled list plus the hand-made textbook words."""
    by_hand = DEFAULT_HINDI_LEXICON | REPEATED_UNIT_WORDS | BOOK_WORDS
    extra = {normalize_word(word) for word in by_hand}
    return frozenset(default_frequencies().keys() - LIST_TYPOS | extra)


@lru_cache(maxsize=1)
def _blocked_forms() -> FrozenSet[str]:
    return frozenset(_plain(word) for word in BLOCKED_WORDS)


def _plain(word: str) -> str:
    """One spelling for ण्ड and ंड, ँ and ं, ड़ and ड."""
    word = unicodedata.normalize("NFD", normalize_word(word)).replace("\u093c", "")
    return word.replace("ँ", "ं").replace("ण्", "ं")


def is_blocked(word: str) -> bool:
    """True for an obscene word. No correction may ever produce one."""
    return _plain(word) in _blocked_forms()


def is_known(word: str, words: Collection[str]) -> bool:
    """True when *word*, or the same word in its other common spelling, is in *words*.

    The other spellings are: without the loan nukta (क़लम, कलम) and with anusvara
    in place of chandrabindu (यात्राएँ, यात्राएं).
    """
    if word in words:
        return True
    word = normalize_word(word)
    if word in words:
        return True
    plain = _LOAN_NUKTA_RE.sub(r"\1", word)
    return plain in words or plain.replace("ँ", "ं") in words

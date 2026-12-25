"""Word-list-gated repair of Unicode Devanagari that a PDF engine damaged.

Many InDesign/PDFium files make every PDF engine return parts of a word twice:
``स्वावामी`` for ``स्वामी``, ``ययाद`` for ``याद``, ``लििखए`` for ``लिखिए``. The
page is right; only the extracted text is wrong.

The rule, with no exception: a word is changed only when it is **not** a known word
and **exactly one** repair gives a known word. Otherwise it stays as it is and is
reported in :attr:`RepairReport.unresolved`.

Repairs: take out a repeated sign, consonant or syllable; move a doubled ``ि`` to
the next consonant; move every ``ि`` that stands before its consonant (``िलए`` for
``लिए``, as some PDFs store it); join a word that was split by a space. A word can be
damaged in several places, so repairs are combined; the smallest number of them that
reaches a known word counts, and at that number there must be only one answer.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Collection, Dict, List, Optional, Set, Tuple

from lipi.wordlist import is_known, normalize_word

WORD_CHARS = "\u0900-\u0963\u0970-\u097f"
_TOKEN_RE = re.compile(f"[{WORD_CHARS}\u200c\u200d]*[{WORD_CHARS}][{WORD_CHARS}\u200c\u200d]*")
# Engines split a word after a halant or one of these signs (संके त, सुकु मार) ...
_SPLIT_LEFT_RE = re.compile("[\u094d\u0941\u0942\u0943\u0947\u0948\u0902\u093f]$")
# ... or in front of a conjunct (प्र श्न), or around a single letter (ग्या र ह).
_SPLIT_RIGHT_RE = re.compile("^[\u0915-\u0939]\u094d")
_JOIN_GAP_RE = re.compile("[ \t\u00a0]{1,3}")

_CONSONANT = "[\u0915-\u0939\u0958-\u095f]\u093c?"
_VOWEL = "[\u0904-\u0914\u0960\u0961]"
_SIGN = "[\u0900-\u0903\u093c\u093e-\u094d\u0962\u0963]"
_SIGN_NO_HALANT = "[\u0900-\u0903\u093e-\u094c\u0962\u0963]"
_CLUSTER = f"(?:{_CONSONANT}\u094d)*{_CONSONANT}"
# What an engine repeats. A unit never ends in a halant: त्त् in महत्त्व is spelling.
_UNIT_RE = re.compile(f"{_SIGN}+|(?:{_CLUSTER}|{_VOWEL}){_SIGN_NO_HALANT}*")
_VOWEL_RE = re.compile(_VOWEL)
_MAX_UNIT = 8
_DOUBLED_I_RE = re.compile(f"िि({_CLUSTER})(?!{_SIGN})")

# Some PDFs store ि where it is drawn, before its consonant. That shows when ि has no
# consonant before it (िलए, पंिक्त). In किवता for कविता only the rest of the text shows it.
_DRAWN_I_RE = re.compile(f"(?<![\u0915-\u0939\u0958-\u095f\u093cि])ि({_CLUSTER})")
_I_CLUSTER_RE = re.compile(f"ि({_CLUSTER})")

# A whole word said twice is often real (चोंचों, लीली), so it is only halved when
# the half is one of these, which nobody writes twice without a space.
_HALVES = frozenset("है हूँ हैं था थी थे या में से की हो तो ये".split())

# Spellings that no Hindi word has.
_MALFORMED_RE = re.compile(
    "^[\u0900-\u0903\u093a-\u094f\u0962\u0963]"  # starts with a sign
    "|[\u093e-\u094c][\u093c\u093e-\u094d]"  # vowel sign, then another sign
    "|\u094d[\u0900-\u0903\u093c\u093e-\u094d]"  # halant, then a sign
    "|[\u0900-\u0903][\u0900-\u0903\u093c\u093e-\u094d]"  # nasal, then a sign
    "|[\u0904-\u0914][\u093c\u093e-\u094d]"  # full vowel, then a vowel sign
    "|[^कखगजडढफय]\u093c"  # nukta on a letter that has none
)

_MIN_DRAWN_I = 3
_MAX_STEPS = 6
_MAX_FORMS = 3000


def single_repairs(word: str) -> Set[str]:
    """Every form that one repair of *word* gives, known or not."""
    forms: Set[str] = set()
    for start in range(len(word)):
        for size in range(1, min(_MAX_UNIT, (len(word) - start) // 2) + 1):
            unit = word[start : start + size]
            if size > 1 and unit * 2 == word and unit not in _HALVES:
                continue
            if start == 0 and _VOWEL_RE.match(unit):
                continue  # आआआह, ईईजी
            if unit == word[start + size : start + 2 * size] and _UNIT_RE.fullmatch(unit):
                forms.add(word[:start] + word[start + size :])
    for match in _DOUBLED_I_RE.finditer(word):
        forms.add(word[: match.start()] + "ि" + match.group(1) + "ि" + word[match.end() :])
    forms.discard(word)
    return forms


def is_malformed(word: str) -> bool:
    """True when *word* has a spelling that no Hindi word has."""
    return bool(_MALFORMED_RE.search(normalize_word(word)))


def looks_damaged(word: str) -> bool:
    """True when *word* repeats a unit or is malformed. Real words can repeat too."""
    return is_malformed(word) or bool(single_repairs(normalize_word(word)))


def has_drawn_i(word: str) -> bool:
    """True when a ``ि`` in *word* has no consonant before it, as in ``िलए``."""
    return bool(_DRAWN_I_RE.search(normalize_word(word)))


def move_drawn_i(word: str) -> str:
    """*word* with every ``ि`` moved behind the consonants that follow it."""
    return _I_CLUSTER_RE.sub(r"\1ि", normalize_word(word))


def drawn_i_forms(word: str) -> Set[str]:
    """*word* with every ``ि`` moved, and with only the impossible ones moved.

    ``िलिखए`` needs the first (``लिखिए``), ``िवभिन्न`` the second (``विभिन्न``).
    """
    word = normalize_word(word)
    return {move_drawn_i(word), _DRAWN_I_RE.sub(r"\1ि", word)} - {word}


def find_repairs(word: str, words: Collection[str], drawn_i: bool = False) -> Tuple[str, ...]:
    """Known words that the fewest repairs of *word* reach. Empty for a known word.

    *drawn_i* says that the text stores ``ि`` before its consonant, so that ``किवता``
    may be read as ``कविता``. ``िलए`` shows it by itself.
    """
    if is_known(word, words):
        return ()
    word = normalize_word(word)
    seen = {word}
    forms = {word}
    for step in range(_MAX_STEPS):
        forms = {new for form in forms for new in single_repairs(form)}
        if step == 0 and (drawn_i or has_drawn_i(word)):
            forms |= drawn_i_forms(word)
        forms -= seen
        if not forms:
            break
        found = sorted(form for form in forms if is_known(form, words))
        if found:
            return tuple(found)
        seen |= forms
        if len(seen) > _MAX_FORMS:
            break
    return ()


@dataclass
class RepairReport:
    """What :func:`repair_text` did and what it left alone."""

    tokens_seen: int = 0
    unknown_tokens: int = 0
    repaired: Counter = field(default_factory=Counter)  # (from, to) -> times
    unresolved: Counter = field(default_factory=Counter)  # damaged-looking word -> times
    options: Dict[str, Tuple[str, ...]] = field(default_factory=dict)  # word -> several answers

    @property
    def repaired_count(self) -> int:
        return sum(self.repaired.values())

    def unresolved_rows(self, limit: Optional[int] = None) -> List[Dict[str, object]]:
        """Unresolved words, most frequent first, with the answers that tied."""
        return [
            {"word": word, "count": count, "options": list(self.options.get(word, ()))}
            for word, count in self.unresolved.most_common(limit)
        ]


def repair_text(text: str, words: Collection[str]) -> Tuple[str, RepairReport]:
    """Repair every damaged word of *text* that has exactly one known answer."""
    report = RepairReport()
    tokens = list(_TOKEN_RE.finditer(text))
    report.tokens_seen = len(tokens)

    known = lru_cache(maxsize=None)(lambda word: is_known(word, words))
    drawn_i = _stores_drawn_i([token.group(0) for token in tokens], words, known)
    repairs = lru_cache(maxsize=None)(lambda word: find_repairs(word, words, drawn_i))

    def answer(word: str) -> Optional[str]:
        """The word itself when known, its only repair, or None."""
        if known(word):
            return word
        found = repairs(word)
        return found[0] if len(found) == 1 else None

    out: List[str] = []
    position = 0
    index = 0
    while index < len(tokens):
        token = tokens[index]
        out.append(text[position : token.start()])
        used, new = _join(text, tokens, index, answer, known)
        if new is None:
            word = token.group(0)
            new = answer(word)
            if not known(word):
                report.unknown_tokens += 1
                if new is None:
                    new = word
                    if looks_damaged(word):
                        report.unresolved[word] += 1
                        if repairs(word):
                            report.options[word] = repairs(word)
        end = tokens[index + used - 1].end()
        old = text[token.start() : end]
        if new != old:
            report.repaired[(old, new)] += 1
        out.append(new)
        position = end
        index += used
    out.append(text[position:])
    return "".join(out), report


def _stores_drawn_i(tokens: List[str], words: Collection[str], known) -> bool:
    """True when most words of the text that have a ``ि`` store it before its consonant."""
    drawn = normal = 0
    for token in tokens:
        if "ि" not in token:
            continue
        if has_drawn_i(token):
            drawn += is_known(move_drawn_i(token), words)
        else:
            normal += known(token)
    return drawn >= _MIN_DRAWN_I and drawn > normal


def _is_split(left: str, right: str, known) -> bool:
    """True when the space between *left* and *right* looks like an engine's, not the page's."""
    left_known, right_known = known(left), known(right)
    if len(left) == 1 or len(right) == 1:
        return True
    if left_known and right_known:
        return False
    return bool(
        _SPLIT_LEFT_RE.search(left)
        or is_malformed(right)
        or right[0] in "ङञणड़ढ़"
        or right[:2] in ("ड\u093c", "ढ\u093c")
        or (not right_known and _SPLIT_RIGHT_RE.search(right))
    )


def _join(text, tokens, index, answer, known) -> Tuple[int, Optional[str]]:
    """Join tokens[index] with the next one or two when only that makes a known word.

    Pieces that are all known, or that can each be repaired alone, are never joined.
    """
    pieces = [tokens[index].group(0)]
    for size in (2, 3):
        if index + size > len(tokens):
            break
        previous, current = tokens[index + size - 2], tokens[index + size - 1]
        if not _JOIN_GAP_RE.fullmatch(text[previous.end() : current.start()]):
            break
        if not _is_split(previous.group(0), current.group(0), known):
            break
        pieces.append(current.group(0))
        if all(answer(piece) is not None for piece in pieces):
            continue
        whole = "".join(pieces)
        joined = answer(whole)
        # A known first piece plus a joined word that itself needs a repair is a guess.
        if joined is not None and (known(whole) or not known(pieces[0])):
            return size, joined
    return 1, None

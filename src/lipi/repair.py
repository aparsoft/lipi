"""Word-list-gated repair of Unicode Devanagari that a PDF engine damaged.

Many InDesign/PDFium files make every PDF engine return parts of a word twice:
``स्वावामी`` for ``स्वामी``, ``ययाद`` for ``याद``, ``लििखए`` for ``लिखिए``. The
page is right; only the extracted text is wrong.

The rule, with no exception: a word is changed only when it is **not** a known word
and **exactly one** repair gives a known word. Otherwise it stays as it is and is
reported in :attr:`RepairReport.unresolved`.

Repairs: take out a repeated sign, consonant or syllable; move a doubled ``ि`` to
the next consonant; move every ``ि`` that stands before its consonant (``िलए`` for
``लिए``) and every ``र्`` that stands after the letter it is drawn over (``चचार्`` for
``चर्चा``), as some PDFs store them; join a word that was split by a space. A word can
be damaged in several places, so repairs are combined; the smallest number of them that
reaches a known word counts, and at that number there must be only one answer.

A repeated letter that has no half letter before it is weak evidence: ``ययाद`` is याद, but
नैनन is a word of old poems and not नैन. Such a repair needs more: other damage in the
word or in the text, a long word, or a common result. See :func:`_is_trusted`.

Two more kinds of damage stand beside a word, not in it:

* a piece of the word before it, repeated after a space (``पृथ्वी ी``, ``शब्द द``). It is
  taken out when the word before it is known and the piece is no word there; see
  :func:`_is_echo`.
* the lost-letter symbol U+FFFD. After ``ि``, ``ं``, ``ँ`` or a syllable like ``र्चा`` it is
  an extra (``वि�भाज्य``, ``चर्चा�``) and goes when that gives a known word. After a letter it
  stands for a letter that is gone: ``क�ा`` is कक्षा, not का. Such a word is left and
  reported; only impossible spellings beside the symbol are repaired.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Collection, Dict, List, Optional, Set, Tuple

from lipi.wordlist import default_frequencies, is_blocked, is_known, normalize_word

WORD_CHARS = "\u0900-\u0963\u0970-\u097f"
LOST = "\ufffd"
_PART = f"[{WORD_CHARS}\u200c\u200d{LOST}]*"
_TOKEN_RE = re.compile(f"{_PART}[{WORD_CHARS}]{_PART}|(?<!\\w){LOST}+(?!\\w)")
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
_STARTS_WITH_SIGN_RE = re.compile(f"^{_SIGN}")
# A half letter that is there twice: प्रश्न्न, शब्द्द, राष्ट्र्राध्यक्ष. After र् the older
# spelling doubles the letter (कर्त्तव्य, धर्म्म), but never an aspirated one (पदार्थ्थों).
# In आद्र्रता for आर्द्रता the extra र is the misplaced one, so द्र्र is not read at all.
_HALF_TWICE_RE = re.compile("(?:(?<!र)|(?=्[खघछझठढथधफभर]))(?<!द(?=्र))(्[क-ह])\\1")
# A letter with its signs that is there twice after a half letter: धक्कीकी, अज्जीजी.
_AFTER_HALF_TWICE_RE = re.compile(f"(?<=्)({_CONSONANT}{_SIGN_NO_HALANT}+)\\1")
# Words where that is the spelling: न्यायालय, व्यायाम, स्नानागार, द्विविमीय.
_REAL_AFTER_HALF_RE = re.compile("न्याया[^र]|व्यायाम|स्नाना[गदर]|द्विवि")
_SIGNS_TWICE_RE = re.compile(f"({_SIGN_NO_HALANT}+)\\1")
_MAX_UNIT = 8
_DOUBLED_I_RE = re.compile(f"िि({_CLUSTER})(?!{_SIGN})")

# Some PDFs store ि where it is drawn, before its consonant. That shows when ि has no
# consonant before it (िलए, पंिक्त). In किवता for कविता only the rest of the text shows it.
_DRAWN_I_RE = re.compile(f"(?<![\u0915-\u0939\u0958-\u095f\u093cि])ि({_CLUSTER})")
_I_CLUSTER_RE = re.compile(f"ि({_CLUSTER})")
# The same PDFs store र् after the letter and signs it is drawn over. A र् at the end of
# a word or before a sign shows it (चचार्, सवार्िधक); शीषर्क for शीर्षक does not.
_DRAWN_R_RE = re.compile(f"(?<=[\u0904-\u0939\u0958-\u095f\u093c\u093e-\u094c])र्(?=$|{_SIGN})")
_CLUSTER_R_RE = re.compile(f"({_CLUSTER}{_SIGN_NO_HALANT}*)र्")
# Word parts that really end in र् (पुनर्-निर्माण).
_ENDS_IN_R = frozenset("पुनर् अंतर् अन्तर् निर् दुर् चतुर् बहिर् प्रातर् स्वर् अहर्".split())

# A whole word said twice is often real (चोंचों, लीली), so it is only halved when
# the half is one of these, which nobody writes twice without a space.
_HALVES = frozenset("है हूँ हैं थी थे या में से की हो तो ये".split())

# Spellings that no Hindi word has.
_MALFORMED_RE = re.compile(
    "^[\u0900-\u0903\u093a-\u094f\u0962\u0963]"  # starts with a sign
    "|[\u093e-\u094c][\u093c\u093e-\u094d]"  # vowel sign, then another sign
    "|\u094d[\u0900-\u0903\u093c\u093e-\u094d]"  # halant, then a sign
    "|[\u0900-\u0903][\u0900-\u0903\u093c\u093e-\u094d]"  # nasal, then a sign
    "|[\u0904-\u0914][\u093c\u093e-\u094d]"  # full vowel, then a vowel sign
    "|[^कखगजडढफय]\u093c"  # nukta on a letter that has none
)

# In चर्चा� the र् is there, so nothing is lost. In चचा� the symbol is the र्.
_EXTRA_LOST_RE = re.compile(f"(?:[िंँ]|र्{_CLUSTER}ा+){LOST}")
_LOST_LETTER_RE = re.compile(f"(?<!{_SIGN})(?<!{LOST}){LOST}|^{_SIGN}")
_BESIDE_LOST_RE = re.compile(f"[^{LOST}]+")

# Short words that can follow a word with the same ending (अनुमान न, रस्सी सी, मुर्गा गा).
# Other syllables count as words when web text has them this often.
_SHORT_WORDS = frozenset("न व आ ए ओ गा बो ढो छू खे पे ते री".split())
_SHORT_WORD_COUNT = 1000
# Common enough in web text (वी as an initial), but not as a word after पृथ्वी or अच्छा.
_NOT_SHORT_WORDS = frozenset("वी छा".split())
# क्या या कैसे is a real question; any other क्या या is क्या with its end repeated.
_AFTER_KYA_YA = frozenset("क्यों कैसे कैसा कैसी कौन कब कहाँ कहां किसे किस कितना कितने कितनी नहीं".split())
# A letter after one of these is the letter itself: 'अक्षर र', 'त् और र'.
_NAMES_A_LETTER = frozenset("और या अक्षर अक्षरों वर्ण वर्णों व्यंजन स्वर मात्रा शब्दांश ध्वनि".split())
_MIN_ECHOES = 3

# Different words with certain damage that show that the whole text is damaged.
_MIN_DAMAGED = 3
# Limits for a repair that only drops a repeated letter; see _is_trusted.
_LONG_WORD = 6
_COMMON_COUNT = 1200
_SHORT_LIMITS = {1: 1000, 2: 1000, 3: 20}
_LETTER_RE = re.compile(f"{_VOWEL}|{_CONSONANT}")

_MIN_DRAWN = 3
_MAX_STEPS = 6
_MAX_FORMS = 3000


def single_repairs(word: str) -> Set[str]:
    """Every form that one repair of *word* gives, known or not."""
    return set(_repairs_with_strength(word))


def _repairs_with_strength(word: str) -> Dict[str, bool]:
    """``{form: strong}`` for one repair of *word*.

    Only the drop of a letter that repeats without a half letter before it is weak.
    """
    forms: Dict[str, bool] = {}
    for start in range(len(word)):
        for size in range(1, min(_MAX_UNIT, (len(word) - start) // 2) + 1):
            unit = word[start : start + size]
            if size > 1 and unit * 2 == word and unit not in _HALVES:
                continue
            if start == 0 and _VOWEL_RE.match(unit):
                continue  # आआआह, ईईजी
            if unit == word[start + size : start + 2 * size] and _UNIT_RE.fullmatch(unit):
                form = word[:start] + word[start + size :]
                strong = bool(_STARTS_WITH_SIGN_RE.match(unit)) or word[start - 1 : start] == "्"
                forms[form] = forms.get(form, False) or strong
    for match in _HALF_TWICE_RE.finditer(word):
        forms[word[: match.start()] + match.group(1) + word[match.end() :]] = True
    for match in _DOUBLED_I_RE.finditer(word):
        forms[word[: match.start()] + "ि" + match.group(1) + "ि" + word[match.end() :]] = True
    forms.pop(word, None)
    return forms


def is_malformed(word: str) -> bool:
    """True when *word* has a spelling that no Hindi word has."""
    return bool(_MALFORMED_RE.search(normalize_word(word)))


def has_impossible_spelling(word: str) -> bool:
    """True for :func:`is_malformed` words and for ``प्रश्न्न``, ``चचार्`` and U+FFFD."""
    word = normalize_word(word)
    return LOST in word or is_malformed(word) or has_drawn_r(word) or bool(_HALF_TWICE_RE.search(word))


def suggest_form(word: str) -> Optional[str]:
    """*word* without its certain repeats, or None when it has none or the answer is open.

    Certain are a sign that is there twice (``शुद्धगतीीक``), a half letter that is there
    twice (``भिन्न्न``), and a letter with its signs twice after a half letter
    (``पोन्नीनी``). The form need not be a known word, so it is for a person to check.
    """
    word = normalize_word(word)
    if LOST in word or _DOUBLED_I_RE.search(word) or _REAL_AFTER_HALF_RE.search(word):
        return None
    form = word
    while True:
        shorter = _HALF_TWICE_RE.sub(r"\1", form)
        shorter = _SIGNS_TWICE_RE.sub(r"\1", shorter)
        shorter = _AFTER_HALF_TWICE_RE.sub(r"\1", shorter)
        if shorter == form:
            break
        form = shorter
    if form == word or has_impossible_spelling(form) or is_blocked(form):
        return None
    return form


def looks_damaged(word: str) -> bool:
    """True when *word* repeats a unit or has an impossible spelling. Real words can repeat too."""
    return (
        LOST in word
        or is_malformed(word)
        or has_drawn_r(word)
        or bool(single_repairs(normalize_word(word)))
    )


def has_drawn_i(word: str) -> bool:
    """True when a ``ि`` in *word* has no consonant before it, as in ``िलए``."""
    return bool(_DRAWN_I_RE.search(normalize_word(word)))


def move_drawn_i(word: str) -> str:
    """*word* with every ``ि`` moved behind the consonants that follow it."""
    return _I_CLUSTER_RE.sub(r"\1ि", normalize_word(word))


def has_drawn_r(word: str) -> bool:
    """True when a ``र्`` in *word* has no letter after it to stand on, as in ``चचार्``."""
    word = normalize_word(word)
    return word not in _ENDS_IN_R and bool(_DRAWN_R_RE.search(word))


def move_drawn_r(word: str) -> str:
    """*word* with every ``र्`` moved in front of the letter it is drawn over."""

    def put_in_front(match: re.Match) -> str:
        # No word starts with र् and another consonant.
        return "र्" + match.group(1) if match.start() else match.group(0)

    return _CLUSTER_R_RE.sub(put_in_front, normalize_word(word))


def drawn_forms(word: str, drawn_i: bool = False, drawn_r: bool = False) -> Set[str]:
    """Readings of a *word* that stores ``ि`` and ``र्`` where they are drawn.

    *drawn_i* and *drawn_r* say that the whole text does so. Without them the word has
    to show it. ``िलिखए`` needs every ``ि`` moved (``लिखिए``), ``िवभिन्न`` only the
    impossible one (``विभिन्न``), so both readings are given.
    """
    word = normalize_word(word)
    shows_i = has_drawn_i(word)
    forms = {word}
    if drawn_r or shows_i or has_drawn_r(word):
        forms.add(move_drawn_r(word))
    if drawn_i or shows_i:
        for form in tuple(forms):
            forms |= {move_drawn_i(form), _DRAWN_I_RE.sub(r"\1ि", form)}
    return forms - {word}


def drop_extra_lost(word: str) -> Optional[str]:
    """*word* without U+FFFD, or None when the symbol may stand for a letter that is gone."""
    word = normalize_word(word)
    if not _EXTRA_LOST_RE.search(word) or _LOST_LETTER_RE.search(word):
        return None
    return word.replace(LOST, "")


def find_repairs(
    word: str,
    words: Collection[str],
    drawn_i: bool = False,
    drawn_r: bool = False,
    damaged_text: bool = False,
) -> Tuple[str, ...]:
    """Known words that the fewest repairs of *word* reach. Empty for a known word.

    *drawn_i* and *drawn_r* say that the text stores ``ि`` before its consonant or ``र्``
    after its letter, so that ``किवता`` may be read as ``कविता`` and ``शीषर्क`` as
    ``शीर्षक``. ``िलए`` and ``चचार्`` show it by themselves. *damaged_text* says that the
    text has other damaged words (:func:`is_damaged_text`), so that a repeated letter is
    likely damage too.
    """
    found = _reach_known(word, words, drawn_i, drawn_r)
    if not any(found.values()):  # nothing but dropped letters
        found = {form: False for form in found if _is_trusted(word, form, damaged_text)}
    return tuple(sorted(found))


def _reach_known(
    word: str, words: Collection[str], drawn_i: bool = False, drawn_r: bool = False
) -> Dict[str, bool]:
    """``{known word: strong}`` for the fewest repairs. Strong: not only dropped letters."""
    if LOST in word:
        plain = drop_extra_lost(word)
        if plain is None:
            return {}
        if is_known(plain, words):
            return {plain: True}
        word = plain
    if is_known(word, words):
        return {}
    word = normalize_word(word)
    seen = {word}
    forms = {word: False}
    for step in range(_MAX_STEPS):
        reached: Dict[str, bool] = {}
        for form, form_strong in forms.items():
            for new, strong in _repairs_with_strength(form).items():
                reached[new] = reached.get(new, False) or strong or form_strong
        if step == 0:
            reached.update(dict.fromkeys(drawn_forms(word, drawn_i, drawn_r), True))
        forms = {form: strong for form, strong in reached.items() if form not in seen}
        if not forms:
            break
        found = {f: s for f, s in forms.items() if is_known(f, words) and not is_blocked(f)}
        if found:
            return found
        seen |= forms.keys()
        if len(seen) > _MAX_FORMS:
            break
    return {}


def _is_trusted(word: str, form: str, damaged_text: bool) -> bool:
    """May *word* become *form* when that only drops a repeated letter?

    A short result must be a common word in any text: ``टटा`` is not टा. In a text with no
    other damage a word of up to five letters may be a rare word or a name (नैनन, पूनन),
    so the result must be common there too. ``य`` never repeats in a Hindi word unless a half
    letter stands before it. A word that begins with स may have the prefix स- (ससूक्ष्म).
    """
    word = normalize_word(word)
    letters = len(_LETTER_RE.findall(word))
    count = _count(form)
    if count is None:
        return True  # from the caller's own words
    if count < _SHORT_LIMITS.get(letters, 0):
        return False
    if damaged_text:
        return True
    if word.startswith("सस"):
        return False
    return letters >= _LONG_WORD or count >= _COMMON_COUNT or (letters > 3 and "यय" in word)


def _count(word: str) -> Optional[int]:
    """Web count of *word* in its commoner spelling, None when it is not in the counted list."""
    counts = default_frequencies()
    found = [counts[w] for w in (word, word.replace("ँ", "ं")) if w in counts]
    return max(found, default=None)


def is_damaged_text(text: str, words: Collection[str]) -> bool:
    """True when at least three different words of *text* have damage that is certain."""
    damaged = 0
    for word in dict.fromkeys(token.group(0) for token in _TOKEN_RE.finditer(text)):
        found = _reach_known(word, words)
        damaged += len(found) == 1 and all(found.values())
        if damaged >= _MIN_DAMAGED:
            return True
    return False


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
        """Unresolved words, most frequent first.

        ``options`` are known words that one could mean: several that tied, or one that is
        too weak to use. ``suggestion`` is :func:`suggest_form`: a form that is not in the
        word list, or None.
        """
        return [
            {
                "word": word,
                "count": count,
                "options": list(self.options.get(word, ())),
                "suggestion": None if self.options.get(word) else suggest_form(word),
            }
            for word, count in self.unresolved.most_common(limit)
        ]


def repair_text(
    text: str, words: Collection[str], damaged_text: Optional[bool] = None
) -> Tuple[str, RepairReport]:
    """Repair every damaged word of *text* that has exactly one known answer.

    *damaged_text* is the answer of :func:`is_damaged_text` for the whole document, when
    *text* is only a part of it. By default *text* is judged alone.
    """
    if damaged_text is None:
        damaged_text = is_damaged_text(text, words)
    report = RepairReport()
    tokens = list(_TOKEN_RE.finditer(text))
    report.tokens_seen = len(tokens)

    known = lru_cache(maxsize=None)(lambda word: is_known(word, words))
    texts = [token.group(0) for token in tokens]
    drawn_i = _stores_drawn(texts, "ि", has_drawn_i, words, known)
    drawn_r = _stores_drawn(texts, "र्", has_drawn_r, words, known)
    repairs = lru_cache(maxsize=None)(
        lambda word: find_repairs(word, words, drawn_i, drawn_r, damaged_text)
    )

    def answer(word: str) -> Optional[str]:
        """The word itself when known, its only repair, or None."""
        if known(word):
            return word
        found = repairs(word)
        return found[0] if len(found) == 1 else None

    echoes = _find_echoes(text, tokens, answer, known)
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
                    new = _repair_beside_lost(word, answer) if LOST in word else word
                    if looks_damaged(word):
                        report.unresolved[new] += 1
                        options = tuple(sorted(_reach_known(word, words, drawn_i, drawn_r)))
                        if options:
                            report.options[word] = options
        while index + used in echoes:
            used += 1
        end = tokens[index + used - 1].end()
        old = text[token.start() : end]
        if new != old:
            report.repaired[(old, new)] += 1
        out.append(new)
        position = end
        index += used
    out.append(text[position:])
    return "".join(out), report


def _repair_beside_lost(word: str, answer) -> str:
    """*word* with the impossible spellings beside its U+FFFD repaired: ``पप�ोंों`` keeps ``पप``."""

    def repair(match: re.Match) -> str:
        part = match.group(0)
        return (is_malformed(part) and answer(part)) or part

    return _BESIDE_LOST_RE.sub(repair, word)


def _find_echoes(text: str, tokens, answer, known) -> Set[int]:
    """Indexes of the tokens that only repeat the end of the word before them."""
    sure: Set[int] = set()
    likely: Set[int] = set()
    left = ""
    for index, token in enumerate(tokens):
        piece = normalize_word(token.group(0))
        before = tokens[index - 1] if index else None
        if before and _JOIN_GAP_RE.fullmatch(text[before.end() : token.start()]):
            after = tokens[index + 1].group(0) if index + 1 < len(tokens) else ""
            verdict = _is_echo(left, piece, after, known)
            if verdict and not _STARTS_WITH_SIGN_RE.match(piece):
                if _is_letter_list(text, token):
                    verdict = None
            if verdict:
                (sure if verdict == "sure" else likely).add(index)
                continue  # the next piece may repeat the same word
        left = normalize_word(answer(token.group(0)) or "")
    return sure | likely if len(sure) >= _MIN_ECHOES else sure


def _is_echo(left: str, piece: str, after: str, known) -> Optional[str]:
    """Does *piece* repeat the end of the known word *left*? ``"sure"``, ``"likely"`` or None.

    A likely one (``विद्यालय य``) is only taken out of a text that has sure ones too: in a
    clean primer the letter can be meant.
    """
    if not left or left == piece or not left.endswith(piece) or not _UNIT_RE.fullmatch(piece):
        return None
    if _STARTS_WITH_SIGN_RE.match(piece):
        return None if left == "मात्रा" else "sure"  # 'आ की मात्रा ा' names the sign
    if left == "क्या":  # the piece is या
        return None if normalize_word(after) in _AFTER_KYA_YA else "sure"
    if _is_short_word(piece) or left in _NAMES_A_LETTER:
        return None
    if after and not known(after) and known(piece + after):
        return None  # the start of the next word
    return "sure" if left.endswith("्" + piece) else "likely"


def _is_short_word(piece: str) -> bool:
    if piece in _SHORT_WORDS:
        return True
    if len(piece) == 1 or piece in _NOT_SHORT_WORDS:
        return False
    return default_frequencies().get(piece, 0) >= _SHORT_WORD_COUNT


def _is_letter_list(text: str, token) -> bool:
    """True on a line of nothing but words and letters: ``आम म  जल ल``."""
    start = text.rfind("\n", 0, token.start()) + 1
    end = text.find("\n", token.end())
    line = [m.group(0) for m in _TOKEN_RE.finditer(text[start : end if end >= 0 else len(text)])]
    letters = line[1::2]
    if len(line) % 2 or any(len(x) > 1 or _STARTS_WITH_SIGN_RE.match(x) for x in letters):
        return False
    # One pair alone is a list when the word is a plain one; 'शब्द द' is damage.
    return len(line) > 2 or not line[0].endswith("्" + line[1])


def _stores_drawn(tokens: List[str], sign: str, shows, words: Collection[str], known) -> bool:
    """True when most words of the text that have *sign* store it where it is drawn."""
    drawn = normal = 0
    for token in tokens:
        if sign not in token:
            continue
        if shows(token):
            drawn += any(is_known(form, words) for form in drawn_forms(token))
        else:
            normal += known(token)
    return drawn >= _MIN_DRAWN and drawn > normal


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

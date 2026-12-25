"""Find URLs, e-mail addresses and English words inside legacy-font text.

KrutiDev and Chanakya store Hindi as Latin letters, so ``eSa`` is ``मैं`` and
``book`` is English, in the same bytes. A token is taken as English when it is a
link or an address, a common English word, or an English-looking word next to one.
Whatever converts to a known Hindi word stays Hindi unless English stands on every
side of it. On a line, or in a text, that is mostly English, only known Hindi words
are converted.
"""

from __future__ import annotations

import re
from typing import Callable, List, Tuple

_LINK_RE = re.compile(
    r"""(?<![A-Za-z0-9])(?:
        (?:https?|ftp)://[^\s\u0900-\u097f<>"]+
      | www\.[^\s\u0900-\u097f<>"]+
      | [A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}
      | (?:[A-Za-z0-9-]+\.)*[A-Za-z0-9-]{3,}\.(?:com|org|net|edu|gov|info|(?:nic|gov|ac|co|org)\.in|in)
        (?![A-Za-z0-9.])(?:/[^\s\u0900-\u097f<>"]*)?
      | [A-Za-z0-9_-]+\.(?:indd|pdf|html?|jpe?g|png|docx?|pptx?|xlsx?|txt)(?![A-Za-z0-9])
    )""",
    re.VERBOSE,
)
_TOKEN_RE = re.compile(r"[^\s\u0900-\u097f]+")
# Signs around a word that are not part of it. The others are letters in KrutiDev
# (> is झ, [ is ख्), so a token that starts with one is Hindi.
_LEADING = "\"'(“‘*–—-"
_TRAILING = "\"'()[]{}<>,.;:!?*-–—/|”’"
# Punctuation kept with an English word. Brackets [ ] { } are not: KrutiDev writes a
# comma as ] and other letters as the rest.
_OPENING, _CLOSING = "\"'(“‘", "\"').,;:!?”’"
_MOSTLY_ENGLISH_LINE = 0.6
_MOSTLY_ENGLISH_TEXT = 0.4
_ENGLISH_SHAPE_RE = re.compile(r"(?:[A-Za-z][a-z]+|[A-Z]{3,})(?:['’-][A-Za-z]?[a-z]+)*")
_ENGLISH_ENDING_RE = re.compile(r"[A-Za-z][a-z]{2,}(?:tion|tions|sion|ment|ments|ness|ing|able|ology|graphy)")

ENGLISH_WORDS = frozenset(
    """
    a about above across act activities activity add address after again against age air all almost along
    already also although always am among an and animal animals another answer answers any anything are area
    around art as ask at author available away back bad based be because been before began begin being below
    best better between big bird birds black blue board body book books both box boy boys bring brought build
    but buy by call called came can cannot car care carry case cat centre center central chapter chapters
    child children choose city class classes clean clear close code cold colour color come common company
    complete computer contents copy copyright correct could council country course cut data date day days
    delhi department design development did different digital discuss do does dog done door down draw drawing
    during each early earth easy eat edition education educational email end english enough even evening ever
    every example examples exercise exercises experience eye eyes face fact family far farmer father feel few
    figure fill find fire first fish five flower flowers fly follow following food for form found four free
    friend friends from full fun game games gave get girl girls give given go god going gold good government
    great green group grow guide had half hand hands happy hard has have he head health hear heart hello help
    her here high him himself hindi his history home house how however human hundred i idea if important in
    india indian information institute international internet into is isbn issue it its itself join just keep
    kind king knew know known land language large last late later learn learning left less lesson lessons let
    letter letters level library life light like line link links list listen little live living long look love
    low made mail make man many map maths may me mean means men middle milk mobile money more morning most
    mother mountain move much music must my name national natural nature near need never new news next nice
    night no north not note notes nothing now number numbers of off office official often old on once one only
    open or order other others our out over own page pages paper parents part parts people person phone
    photo picture pictures place plant plants play please point poem poems possible practice press print
    printed private problem project public publication published publisher put question questions quick quiet
    rain ran read reader reading ready real red registered report reprint research reserved rest right rights
    river road room round run said same saw say says school schools science sea second secretary section see
    seen send sentence sentences set seven several she short should show side simple since sing six skills sky
    small so social society some something song songs soon sound south special stand start state states still
    stop story stories street student students study subject such summer sun support sure system table take
    talk teach teacher teachers team tell ten test text textbook than that the their them themselves then
    there these they thing things think third this those thought three through time title to today together
    told too took top toward town training travel tree trees true try turn two type under unit units
    university until up upon us use used useful using version very video view village visit voice walk want war
    warm was watch water way we web website week well went were west what when where which while white who
    whole whose why wide wiki wikipedia will wind window with within without woman women word words work world
    worksheet would write writer writing written year years yellow yes yet you young your youtube google
    cbse ncert isbn pdf html http https www com org qr usa uk un who unesco unicef iit ict
    """.split()
)


def _is_english(core: str) -> bool:
    return bool(_ENGLISH_SHAPE_RE.fullmatch(core)) and (
        core.lower() in ENGLISH_WORDS or bool(_ENGLISH_ENDING_RE.fullmatch(core))
    )


def _could_be_english(core: str) -> bool:
    """English in shape: normal capitals, a vowel, and vowels as often as English has them."""
    vowels = sum(ch in "aeiouyAEIOUY" for ch in core)
    return bool(_ENGLISH_SHAPE_RE.fullmatch(core)) and 4 * vowels >= len(core)


def protected_spans(text: str, is_hindi: Callable[[str], bool]) -> List[Tuple[int, int]]:
    """``(start, end)`` parts of *text* that a legacy converter must not touch.

    *is_hindi* tells whether a token converts to a known Hindi word.
    """
    if not re.search("[A-Za-z]", text):
        return []
    links = [match.span() for match in _LINK_RE.finditer(text)]
    links = [(start, start + len(text[start:end].rstrip(".,;:!?)]}'\""))) for start, end in links]

    lines = []
    for line in re.finditer(r"[^\n]+", text):
        tokens = _tokens(text, line.start(), line.end(), links)
        # ' is also श्, so read the word with the sign before it as well.
        hindi = [
            is_hindi(core)
            or (start > 0 and text[start - 1] == "'" and is_hindi("'" + core))
            for start, _, core in tokens
        ]
        lines.append((tokens, hindi, _label(tokens, hindi)))

    words = [label for tokens, _, labels in lines for label in _word_labels(tokens, labels)]
    english_text = len(words) >= 3 and sum(words) >= _MOSTLY_ENGLISH_TEXT * len(words)
    spans: List[Tuple[int, int]] = []
    for tokens, hindi, labels in lines:
        words = _word_labels(tokens, labels)
        english_line = len(words) >= 3 and sum(words) >= _MOSTLY_ENGLISH_LINE * len(words)
        if english_text or english_line:
            labels = [
                label or not reads_hindi or _is_english(core)
                for (_, _, core), reads_hindi, label in zip(tokens, hindi, labels)
            ]
        spans.extend(_with_punctuation(text, t) for t, label in zip(tokens, labels) if label)
    return sorted(links + spans)


def _word_labels(tokens, labels) -> List[bool]:
    """The labels of the tokens that have a letter in them."""
    return [
        bool(label)
        for (_, _, core), label in zip(tokens, labels)
        if any(ch.isalpha() for ch in core)
    ]


def _with_punctuation(text: str, token) -> Tuple[int, int]:
    start, end, _ = token
    while start and text[start - 1] in _OPENING:
        start -= 1
    while end < len(text) and text[end] in _CLOSING:
        end += 1
    return start, end


def _tokens(text, line_start, line_end, links) -> List[Tuple[int, int, str]]:
    tokens = []
    for match in _TOKEN_RE.finditer(text, line_start, line_end):
        start, end = match.span()
        if any(start < link_end and link_start < end for link_start, link_end in links):
            continue
        core = match.group(0).lstrip(_LEADING).rstrip(_TRAILING)
        if core:
            start += match.group(0).index(core)
            tokens.append((start, start + len(core), core))
    return tokens


def _label(tokens, hindi) -> List:
    """True: English. None: not known to be English."""
    labels: List = [
        True if _is_english(core) and not reads_hindi else None
        for (_, _, core), reads_hindi in zip(tokens, hindi)
    ]

    changed = True
    while changed:
        changed = False
        for index, (_, _, core) in enumerate(tokens):
            if labels[index]:
                continue
            sides = [labels[i] for i in (index - 1, index + 1) if 0 <= i < len(tokens)]
            if not any(ch.isalpha() for ch in core):  # "Class 5", "Reprint 2026-27"
                english = bool(labels[index - 1] if index else any(sides))
            elif hindi[index]:
                english = _is_english(core) and bool(sides) and all(sides)
            else:
                english = _could_be_english(core) and any(sides)
            if not english and len(core) == 1 and core.isupper():
                english = len(sides) == 2 and all(sides)
            if english:
                labels[index] = changed = True
    return labels

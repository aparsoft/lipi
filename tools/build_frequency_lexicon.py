#!/usr/bin/env python3
"""
Build a SymSpell frequency dictionary from a clean Hindi corpus.

The output is a UTF-8 text file with ``<word> <count>`` per line, suitable
for ``SymSpellHindiCorrector.load_dictionary``.

Recommended sources (download separately, MIT/CC-licensed):

* IndicCorp v2 — https://ai4bharat.iitm.ac.in/datasets/indiccorp
* OSCAR-2301 (hi)  — https://huggingface.co/datasets/oscar-corpus/OSCAR-2301
* Samanantar (hi side) — https://ai4bharat.iitm.ac.in/datasets/samanantar
* Wikipedia hi dump — https://dumps.wikimedia.org/hiwiki/

Usage::

    # plain text files
    python tools/build_frequency_lexicon.py corpus/*.txt -o hindi_freq.txt

    # gzipped or HuggingFace JSONL with a "text" field
    python tools/build_frequency_lexicon.py shard.jsonl.gz \\
        --jsonl-field text --min-count 5 -o hindi_freq.txt

    # the bundled list (src/lipi/data/hindi_freq.txt, see HINDI_FREQ_SOURCE.md):
    # read 500 MB of each Hindi shard of IndicCorp v2 (CC-0), then clean
    B=https://huggingface.co/datasets/ai4bharat/IndicCorpV2/resolve/main/data
    python tools/build_frequency_lexicon.py $B/hi-1.txt $B/hi-2.txt $B/hi-3.txt \\
        --max-bytes 500000000 --clean --min-token-length 1 -o src/lipi/data/hindi_freq.txt
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import re
import sys
import unicodedata
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Iterator

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from lipi.repair import is_malformed, move_drawn_i, single_repairs  # noqa: E402

WORD_RE = re.compile(r"[\u0900-\u0963\u0970-\u097f]+")

# Words that really end in a halant. Any other word with one is a piece of a word
# that the web page had split ("प्रश् न"), so --clean drops it.
HALANT_WORDS = frozenset(
    """
    अर्थात् पश्चात् परिषद् भगवान् सन् महान् विद्वान् श्रीमान् जगत् पृथक् सम्यक् साक्षात्
    विद्युत् बृहत् वृहत् सत् तत् हनुमान् वाक् दिक् किंचित् किञ्चित् कदाचित् स्वयम् अहम् एवम्
    शरद् संसद् उपनिषद् राजन् आत्मन् सम्राट् षट् विराट् चित् वरन् सतत् बुद्धिमान् बलवान् आयुष्मान्
    मूल्यवान् गुणवान् धनवान् भाग्यवान् ज्ञानवान् हठात् अकस्मात् बलात् दैवात् तत्पश्चात् यत् विपद्
    आपद् सुहृद् संपद् सम्पद् त्वक् ऋक् सम्वत् संवत् यावत् तावत् पुनर् वणिक् भिषक् परिव्राट् सरित्
    तड़ित् मरुत् वंदेमातरम् वन्देमातरम् मातरम् सत्यम् शिवम् सुंदरम् सुन्दरम् शुभम् ओम् प्राक् ईषत्
    विधिवत् पूर्ववत् यथावत् आत्मवत् तद्वत् मित्रवत् पुत्रवत् अन्यत् ब्रह्मन् श्रीमन् महत् एतत्
    """.split()
)
# (uses, ratio): a word used fewer times than `uses` is a typo when the form without
# its repeated unit is over `ratio` times more common (कका 15, का 1,570,772).
# Real words stay in, even rare ones: गगरी 7, गरी under 700.
REPEAT_TYPO_LIMITS = ((10, 100), (60, 1000))
# A whole word said twice is often a name (लीली, जोजो), so it needs fewer uses.
REDUPLICATION_MIN_COUNT = 20
# The limits above also catch these. Read by hand and kept: they are real.
REPEAT_REAL_WORDS = frozenset(
    """
    सममिति एकक ककार काकाजी मानन बबनी तूतू मीमी मेमे सासा करीरी सीसीटी सीसीएम एएपी एससीसी एससीपी
    एसपीपी एएसडीओ एनडीएए एएलजी एएमपी एलईईडी एनआरसीसी आईसीसीयू बीएएसएफ सीएएम जीजीएम टीटीआई
    सीटीटी फास्टटैग
    """.split()
)

_LETTER = "[\u0915-\u0939\u0958-\u095f]\u093c?"
_CLUSTER = f"(?:{_LETTER}\u094d)*{_LETTER}"
_SIGNS = "[\u0900-\u0903\u093e-\u094c]*"
# Some web pages store ि and the र् over a letter where they are drawn (गित for गति,
# सावर्जनिक for सार्वजनिक), and some move ि too far (पुलसि for पुलिस).
_LATE_R_RE = re.compile(f"({_CLUSTER}{_SIGNS})र्(?={_LETTER})")
_EARLY_I_RE = re.compile(f"(?<=[\u0915-\u0939\u0958-\u095f\u093c])ि({_CLUSTER})(?![\u093e-\u094d])")
_LATE_I_RE = re.compile(f"(?<=[\u0915-\u0939\u0958-\u095f\u093c])({_CLUSTER})ि")
# Such a form is a typo when the right one is over this many times more common ...
MISPLACED_TYPO_RATIO = 20
# ... except these, which are words of their own.
MISPLACED_REAL_WORDS = frozenset(
    """
    मिलक शिन सुमति कटि किनका समि वनि हरिण रबिन अश्वनि सखि रक्षति जनि करिन सहति मसि किल्क मुसिलम
    """.split()
)


def _misplaced_sources(word: str) -> set[str]:
    """Words that turn into *word* when one ``ि`` or ``र्`` is put in the wrong place."""
    forms = {move_drawn_i(word)}
    for pattern, new in ((_LATE_R_RE, r"र्\1"), (_EARLY_I_RE, r"\1ि"), (_LATE_I_RE, r"ि\1")):
        for match in pattern.finditer(word):
            forms.add(word[: match.start()] + match.expand(new) + word[match.end() :])
    return forms - {word}


def clean_counter(counter: Counter) -> Counter:
    """Drop web typos and split pieces: a wrong entry would protect a damaged word."""
    kept: Counter[str] = Counter()
    for word, count in counter.items():
        if is_malformed(word) or (word.endswith("्") and word not in HALANT_WORDS):
            continue
        half = word[: len(word) // 2]
        said_twice = word == half * 2 and len(half) > 1 and count >= REDUPLICATION_MIN_COUNT
        if not said_twice and word not in REPEAT_REAL_WORDS:
            shorter = max((counter.get(form, 0) for form in single_repairs(word)), default=0)
            if any(count < uses and shorter > ratio * count for uses, ratio in REPEAT_TYPO_LIMITS):
                continue
        if word not in MISPLACED_REAL_WORDS:
            right = max((counter.get(form, 0) for form in _misplaced_sources(word)), default=0)
            if right > MISPLACED_TYPO_RATIO * count:
                continue
        kept[word] = count
    return kept


def iter_url(url: str, max_bytes: int) -> Iterator[str]:
    """Yield whole lines from the first *max_bytes* of *url* without saving them."""
    done, tail = 0, b""
    while done < max_bytes:
        headers = {"Range": f"bytes={done}-{max_bytes - 1}"}
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=60) as response:
            if response.status != 206 and done:
                raise OSError(f"{url}: server does not support resuming")
            before = done
            while done < max_bytes:
                chunk = response.read(min(1 << 22, max_bytes - done))
                if not chunk:
                    break
                done += len(chunk)
                block, _, tail = (tail + chunk).rpartition(b"\n")
                yield block.decode("utf-8", errors="replace")
            if done == before:
                break


def _open_text(path: Path) -> io.TextIOBase:
    if path.suffix == ".gz":
        return io.TextIOWrapper(gzip.open(path, "rb"), encoding="utf-8", errors="replace")
    return path.open("r", encoding="utf-8", errors="replace")


def iter_lines(
    paths: list[Path | str], jsonl_field: str | None, max_bytes: int = 0
) -> Iterator[str]:
    for path in paths:
        if isinstance(path, str):
            yield from iter_url(path, max_bytes)
            continue
        with _open_text(path) as handle:
            for line in handle:
                if jsonl_field:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    text = record.get(jsonl_field)
                    if isinstance(text, str):
                        yield text
                else:
                    yield line


def build_counter(
    paths: list[Path | str],
    jsonl_field: str | None = None,
    min_token_length: int = 2,
    max_bytes: int = 0,
) -> Counter:
    counter: Counter[str] = Counter()
    for line in iter_lines(paths, jsonl_field, max_bytes):
        for token in WORD_RE.findall(unicodedata.normalize("NFC", line)):
            if len(token) < min_token_length:
                continue
            counter[token] += 1
    return counter


def write_dictionary(counter: Counter, output_path: Path, min_count: int) -> int:
    written = 0
    with output_path.open("w", encoding="utf-8") as handle:
        for word, count in counter.most_common():
            if count < min_count:
                break
            handle.write(f"{word} {count}\n")
            written += 1
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("inputs", nargs="+", help="Plain text, .gz, .jsonl(.gz) or https URLs")
    parser.add_argument("-o", "--output", required=True, help="Output dictionary path")
    parser.add_argument(
        "--jsonl-field",
        help="Treat inputs as JSONL and extract this field (e.g. 'text' for OSCAR).",
    )
    parser.add_argument(
        "--min-count",
        type=int,
        default=5,
        help="Drop tokens occurring fewer than this many times (default: 5).",
    )
    parser.add_argument(
        "--min-token-length",
        type=int,
        default=2,
        help="Skip tokens shorter than this (default: 2).",
    )
    parser.add_argument(
        "--max-bytes", type=int, default=0, help="Bytes to read from each URL (needed for URLs)."
    )
    parser.add_argument(
        "--clean", action="store_true", help="Drop malformed words, doubled typos and split pieces."
    )
    args = parser.parse_args(argv)

    paths = [p if p.startswith("https://") else Path(p) for p in args.inputs]
    if args.max_bytes <= 0 and any(isinstance(p, str) for p in paths):
        parser.error("--max-bytes is needed for a URL")
    for path in paths:
        if isinstance(path, Path) and not path.exists():
            print(f"Input not found: {path}", file=sys.stderr)
            return 1

    counter = build_counter(paths, args.jsonl_field, args.min_token_length, args.max_bytes)
    kept = clean_counter(counter) if args.clean else counter
    written = write_dictionary(kept, Path(args.output), args.min_count)

    total_tokens = sum(counter.values())
    unique_tokens = len(counter)
    print(
        f"Read {total_tokens:,} tokens, {unique_tokens:,} unique. "
        f"Wrote {written:,} entries (min_count={args.min_count}) to {args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

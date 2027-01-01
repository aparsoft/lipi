"""Lexicon-based second-stage correction for extracted Hindi text.

A word that is already in the lexicon is never changed, in any mode.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional, Set, Tuple

from lipi.repair import (
    LOST,
    find_repairs,
    has_impossible_spelling,
    is_malformed,
    looks_damaged,
    repair_text,
    suggest_form,
)
from lipi.wordlist import default_words, is_blocked, is_known, normalize_word

_WORD_RE = re.compile("[\u0900-\u0963\u0970-\u097f]+")
# With U+FFFD, so that क�ा is one damaged word and not the words क and ा.
_TOKEN_RE = re.compile("[\u0900-\u0963\u0970-\u097f\ufffd]+")
_DUPLICATE_MARKS_RE = re.compile(r"([ँंः़ािीुूृेैोौ्])\1+")
_SPURIOUS_NUKTA_RE = re.compile(r"[क-ह](?:्)?़")
_NONSTANDARD_NUKTA_RE = re.compile(r"[ञचछझटठतथदधनपबभमयरलवशषसहव](?:्)?़")
_SUSPICIOUS_MARK_SEQUENCE_RE = re.compile(r"[ािीुूृेैोौॉॅ][ँंः]?[ािीुूृेैोौॉॅ]")
_BROKEN_EMATRA_TOKEN_RE = re.compile(r"[ेै][ािीुूृोौ]")
_LEADING_IMATRA_TOKEN_RE = re.compile(r"^ि(?=[\u0900-\u097f])")
_J_IMATRA_SWAP_RE = re.compile(r"ज((?:[क-ह]्)*[क-ह])")
_LEADING_YI_RE = re.compile(r"^यि")
_PRE_CLUSTER_IMATRA_RE = re.compile(r"ि(?=[क-हक़-य़]्)")
_PRE_ANUSVARA_CLUSTER_IMATRA_RE = re.compile(r"ि(?=[ँं][क-हक़-य़])")
_ZERO_WIDTH_RE = re.compile(r"[\u200c\u200d]")
_DUPLICATE_HALANT_RE = re.compile(r"्{2,}")
_HALANT_DUPLICATE_CONSONANT_RE = re.compile(r"्([क-हक़-य़])\1")
# Full repeated-base consonant collapse is safe here because it is only used
# for exact normalized lexicon hits; tokens with no exact candidate are not
# allowed to fall through into fuzzy correction.
_REPEATED_BASE_CONSONANT_RE = re.compile(r"([क-हक़-य़])\1")
_DUPLICATE_MARK_CLUSTER_RE = re.compile(r"([ािीुूृेैोौ][ँं])\1+")
_LOOKUP_SEQUENCE_REPLACEMENTS = (
    ("ांे", "ों"),
    ("ाे", "ो"),
    ("ाै", "ौ"),
    ("ाॉ", "ॉ"),
    ("ेा", "ा"),
    ("ेो", "ो"),
)


def _normalize_lookup_token(word: str) -> str:
    """Normalize noisy tokens before lexicon lookup."""
    word = _ZERO_WIDTH_RE.sub("", word)
    previous = None
    for _ in range(4):
        previous = word
        word = _DUPLICATE_HALANT_RE.sub("्", word)
        word = _HALANT_DUPLICATE_CONSONANT_RE.sub(r"्\1", word)
        word = _REPEATED_BASE_CONSONANT_RE.sub(r"\1", word)
        word = _DUPLICATE_MARKS_RE.sub(r"\1", word)
        word = _DUPLICATE_MARK_CLUSTER_RE.sub(r"\1", word)
        for pattern, replacement in _LOOKUP_SEQUENCE_REPLACEMENTS:
            word = word.replace(pattern, replacement)
        if word == previous:
            break
    return word.replace("़", "").replace("्", "")


def _allowed_distance(token_length: int, max_distance: int) -> int:
    if token_length <= 4:
        return min(max_distance, 1)
    if token_length <= 7:
        return min(max_distance, 2)
    return min(max_distance, 3)


def _levenshtein_distance(source: str, target: str, max_distance: int) -> Optional[int]:
    """Bounded Levenshtein distance with early stopping."""
    if abs(len(source) - len(target)) > max_distance:
        return None

    previous_row = list(range(len(target) + 1))
    for source_index, source_char in enumerate(source, start=1):
        current_row = [source_index]
        row_min = current_row[0]
        for target_index, target_char in enumerate(target, start=1):
            insert_cost = current_row[target_index - 1] + 1
            delete_cost = previous_row[target_index] + 1
            replace_cost = previous_row[target_index - 1] + (source_char != target_char)
            value = min(insert_cost, delete_cost, replace_cost)
            current_row.append(value)
            row_min = min(row_min, value)

        if row_min > max_distance:
            return None
        previous_row = current_row

    distance = previous_row[-1]
    return distance if distance <= max_distance else None


def load_lexicon_words(lexicon_path: Optional[str] = None) -> Set[str]:
    """Load bundled lexicon plus optional user-supplied words."""
    words = set(default_words())
    if not lexicon_path:
        return words

    with open(lexicon_path, "r", encoding="utf-8") as handle:
        for token in _WORD_RE.findall(handle.read()):
            words.add(normalize_word(token))
    return words


def build_contextual_lexicon(
    texts: Iterable[str],
    base_lexicon: Optional[Set[str]] = None,
    min_frequency: int = 2,
    min_token_length: int = 4,
) -> Set[str]:
    """Build a supplemental lexicon from clean repeated tokens in the document set.

    A word that looks damaged is never added: in a damaged chapter the same damaged
    form occurs many times, and adding it would protect it.
    """
    counter: Counter[str] = Counter()
    base_words = base_lexicon or set()

    for text in texts:
        for token in _TOKEN_RE.findall(text):
            if len(token) < min_token_length:
                continue
            if token in base_words:
                continue
            if _SPURIOUS_NUKTA_RE.search(token):
                continue
            if looks_damaged(token):
                continue
            counter[token] += 1

    return {token for token, freq in counter.items() if freq >= min_frequency}


class HindiLexiconCorrector:
    """Lexicon-guided token corrector for optional second-stage cleanup."""

    def __init__(
        self,
        lexicon_words: Optional[Iterable[str]] = None,
        lexicon_path: Optional[str] = None,
        max_distance: int = 2,
        repairs_only: bool = False,
        impossible_only: bool = False,
    ) -> None:
        """
        Args:
            lexicon_words: Use only these words. Default: the bundled word list.
            lexicon_path: Extra words, added to the bundled word list.
            max_distance: Edit distance for fuzzy matches; 0 turns them off.
            repairs_only: Only the repairs of :mod:`lipi.repair` (the "safe" mode).
            impossible_only: After those, change only words with a spelling that no Hindi
                word has. For Unicode text, where any other unknown word may be right.
        """
        self.impossible_only = impossible_only
        self.max_distance = max_distance
        self.repairs_only = repairs_only
        self.lexicon: Set[str] = set(lexicon_words or load_lexicon_words(lexicon_path))
        self._normalized_index: Dict[str, Set[str]] = defaultdict(set)
        self._normalized_cache: Dict[str, str] = {}
        self._words_by_shape: Dict[Tuple[int, str], Set[str]] = defaultdict(set)
        self._index_ready = False

    def _build_index(self) -> None:
        """Index the lexicon for normalized and fuzzy lookups. Built on first use."""
        if self._index_ready:
            return
        self._normalized_index.clear()
        self._normalized_cache.clear()
        self._words_by_shape.clear()
        for word in self.lexicon:
            normalized = _normalize_lookup_token(word)
            if not normalized:
                continue
            self._normalized_index[normalized].add(word)
            self._normalized_cache[word] = normalized
            self._words_by_shape[len(normalized), normalized[0]].add(word)
        self._index_ready = True

    def add_words(self, words: Iterable[str]) -> None:
        new_words = set(words)
        if not new_words:
            return
        self.lexicon.update(new_words)
        self._index_ready = False

    def _repair_direct_j_imatra_swap(self, token: str) -> Optional[str]:
        """Repair a common scrambled-Devanagari ज/ि swap when the candidate is exact."""
        if not (_LEADING_IMATRA_TOKEN_RE.search(token) or _J_IMATRA_SWAP_RE.search(token)):
            return None

        candidate = _LEADING_IMATRA_TOKEN_RE.sub("ज", token)
        candidate = _J_IMATRA_SWAP_RE.sub(lambda match: match.group(1) + "ि", candidate)
        if candidate != token and candidate in self.lexicon:
            return candidate
        return None

    def _repair_stray_imatra_insertion(self, token: str) -> Optional[str]:
        """Drop one stray ि when that yields a unique exact lexicon match."""
        if "ि" not in token:
            return None

        if not (
            _LEADING_YI_RE.search(token)
            or _PRE_CLUSTER_IMATRA_RE.search(token)
            or _PRE_ANUSVARA_CLUSTER_IMATRA_RE.search(token)
        ):
            return None

        matches = {
            token[:index] + token[index + 1 :]
            for index, char in enumerate(token)
            if char == "ि"
            and index < len(token) - 1
            and token[:index] + token[index + 1 :] in self.lexicon
        }
        if len(matches) == 1:
            return next(iter(matches))
        return None

    def _repair_structural_duplication(self, token: str) -> Optional[str]:
        """Repair repeated-halant / repeated-consonant noise when an exact candidate exists."""
        if not (
            _DUPLICATE_HALANT_RE.search(token)
            or _HALANT_DUPLICATE_CONSONANT_RE.search(token)
            or _REPEATED_BASE_CONSONANT_RE.search(token)
            or _DUPLICATE_MARK_CLUSTER_RE.search(token)
        ):
            return None

        candidate = _normalize_lookup_token(token)
        if candidate != token and candidate in self.lexicon:
            return candidate
        return None

    def _suggest_exact(self, token: str) -> Optional[str]:
        """The one lexicon word that a repair of *token* gives, or None."""
        if is_known(token, self.lexicon):
            return token

        repairs = find_repairs(token, self.lexicon)
        if repairs:
            return repairs[0] if len(repairs) == 1 else None
        if self.repairs_only:
            return None

        candidates = {
            self._repair_direct_j_imatra_swap(token),
            self._repair_stray_imatra_insertion(token),
            self._repair_structural_duplication(token),
        } - {None}
        # Dropping every halant and nukta turns प्र into पर, so this lookup is only
        # for spellings that no Hindi word has.
        if not candidates and is_malformed(token):
            self._build_index()
            candidates = self._normalized_index.get(_normalize_lookup_token(token), set())
        return next(iter(candidates)) if len(candidates) == 1 else None

    def _suggest(self, token: str) -> Optional[str]:
        exact_candidate = self._suggest_exact(token)
        if exact_candidate or self.max_distance <= 0:
            return exact_candidate
        if find_repairs(token, self.lexicon) or suggest_form(token):
            return None  # several repairs fit, or the word is not in the list: no guess

        normalized = _normalize_lookup_token(token)
        if (
            not normalized
            or _LEADING_IMATRA_TOKEN_RE.search(token)
            or _J_IMATRA_SWAP_RE.search(token)
            or _BROKEN_EMATRA_TOKEN_RE.search(token)
            or _DUPLICATE_HALANT_RE.search(token)
            or _HALANT_DUPLICATE_CONSONANT_RE.search(token)
            or _REPEATED_BASE_CONSONANT_RE.search(token)
            or _DUPLICATE_MARK_CLUSTER_RE.search(token)
        ):
            return None

        self._build_index()
        allowed_distance = _allowed_distance(len(normalized), self.max_distance)
        best_candidate: Optional[str] = None
        best_score: Optional[tuple[int, int, int]] = None
        tie_count = 0

        for candidate_length in range(
            max(1, len(normalized) - allowed_distance),
            len(normalized) + allowed_distance + 1,
        ):
            for candidate in self._words_by_shape.get((candidate_length, normalized[0]), ()):
                candidate_normalized = self._normalized_cache[candidate]
                distance = _levenshtein_distance(normalized, candidate_normalized, allowed_distance)
                if distance is None:
                    continue

                if _NONSTANDARD_NUKTA_RE.search(token) and token[-1] != candidate[-1]:
                    continue

                if distance > 1:
                    shares_prefix = normalized[:2] == candidate_normalized[:2]
                    shares_suffix = normalized[-3:] == candidate_normalized[-3:]
                    if not (shares_prefix or shares_suffix):
                        continue

                prefix_penalty = 0 if token[:2] == candidate[:2] else 1
                suffix_penalty = 0 if token[-1] == candidate[-1] else 1
                score = (
                    distance,
                    prefix_penalty + suffix_penalty,
                    abs(len(candidate) - len(token)),
                )

                if best_score is None or score < best_score:
                    best_candidate = candidate
                    best_score = score
                    tie_count = 1
                elif score == best_score:
                    tie_count += 1

        if tie_count != 1:
            return None
        return best_candidate

    def _should_consider(self, token: str, min_token_length: int) -> bool:
        if len(token) < min_token_length or is_known(token, self.lexicon):
            return False
        return bool(
            _LEADING_IMATRA_TOKEN_RE.search(token)
            or _J_IMATRA_SWAP_RE.search(token)
            or _DUPLICATE_HALANT_RE.search(token)
            or _HALANT_DUPLICATE_CONSONANT_RE.search(token)
            or _REPEATED_BASE_CONSONANT_RE.search(token)
            or _DUPLICATE_MARK_CLUSTER_RE.search(token)
            or _NONSTANDARD_NUKTA_RE.search(token)
            or _DUPLICATE_MARKS_RE.search(token)
            or _SUSPICIOUS_MARK_SEQUENCE_RE.search(token)
        )

    def correct_text(
        self,
        text: str,
        min_token_length: int = 4,
        damaged_text: Optional[bool] = None,
    ) -> Dict[str, object]:
        """Correct damaged tokens with lexicon-guided replacements.

        *damaged_text*: see :func:`lipi.repair.repair_text`.

        ``stats["unresolved"]`` lists damaged-looking words that were left alone
        because no repair, or more than one, gave a known word.
        """
        corrections: List[Dict[str, str]] = []
        stats: Dict[str, object] = {
            "tokens_seen": 0,
            "tokens_considered": 0,
            "corrected_tokens": 0,
            "corrections": corrections,
            "unresolved_tokens": 0,
            "unresolved": [],
            "lexicon_size": len(self.lexicon),
        }
        if not text:
            return {"text": text, "stats": stats}

        text, report = repair_text(text, self.lexicon, damaged_text)
        changed = Counter(report.repaired)

        if not self.repairs_only:
            answers: Dict[str, Optional[str]] = {}

            def replace_token(match: re.Match) -> str:
                token = match.group(0)
                if LOST in token:
                    return token
                # A word that could be right is left alone (प्ररोह is not परोह).
                if self.impossible_only and not has_impossible_spelling(token):
                    return token
                if token not in answers:
                    answer = self._suggest_exact(token)
                    if answer is None and self._should_consider(token, min_token_length):
                        answer = self._suggest(token)
                    answers[token] = answer
                answer = answers[token]
                if not answer or answer == token or is_blocked(answer):
                    return token
                changed[(token, answer)] += 1
                report.unresolved.pop(token, None)
                return answer

            text = _TOKEN_RE.sub(replace_token, text)

        corrections.extend({"from": old, "to": new} for old, new in list(changed)[:20])
        stats["tokens_seen"] = report.tokens_seen
        stats["corrected_tokens"] = sum(changed.values())
        stats["unresolved_tokens"] = sum(report.unresolved.values())
        stats["tokens_considered"] = stats["corrected_tokens"] + stats["unresolved_tokens"]
        stats["unresolved"] = report.unresolved_rows()
        return {"text": text, "stats": stats}

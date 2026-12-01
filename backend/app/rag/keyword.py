"""Keyword search (BM25) that understands names like ``handleLogin``."""

import math
import re
from collections import Counter, defaultdict

_WORD = re.compile(r"[^\W_]+")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_STOP_WORDS = frozenset(
    "a an and are as at be been by can code could do does explain for from happen "
    "happens how i if in into is it its me of on or please show tell that the their "
    "then there these this to us was what when where which who why will with work "
    "works would you".split())
_K1, _B = 1.5, 0.75


def tokenize(text: str) -> list[str]:
    """Lower-case words; compound names give their parts and the whole."""
    tokens: list[str] = []
    for word in _WORD.findall(text):
        parts = _CAMEL.split(word)
        tokens.extend(part.lower() for part in parts)
        if len(parts) > 1:
            tokens.append(word.lower())
    return tokens


def query_terms(query: str) -> list[str]:
    return list(dict.fromkeys(t for t in tokenize(query) if t not in _STOP_WORDS))


class KeywordIndex:
    """An inverted index: for each word, the documents that contain it."""

    def __init__(self, documents: list[tuple[str, str]]) -> None:
        self.postings: dict[str, list[tuple[str, int]]] = defaultdict(list)
        self.lengths: dict[str, int] = {}
        for key, text in documents:
            counts = Counter(tokenize(text))
            self.lengths[key] = sum(counts.values())
            for token, count in counts.items():
                self.postings[token].append((key, count))
        self.average = sum(self.lengths.values()) / max(len(self.lengths), 1) or 1.0

    def search(self, query: str, count: int) -> list[tuple[str, float, list[str]]]:
        """Return (key, score, matched words), best first."""
        scores: dict[str, float] = defaultdict(float)
        matched: dict[str, list[str]] = defaultdict(list)
        total = len(self.lengths)
        for term in query_terms(query):
            found = self.postings.get(term, [])
            rarity = math.log(1 + (total - len(found) + 0.5) / (len(found) + 0.5))
            for key, frequency in found:
                length = _K1 * (1 - _B + _B * self.lengths[key] / self.average)
                scores[key] += rarity * frequency * (_K1 + 1) / (frequency + length)
                matched[key].append(term)
        best = sorted(scores, key=lambda key: (-scores[key], key))[:count]
        return [(key, scores[key], matched[key]) for key in best]

"""A tiny deterministic embedder, so most tests need no model download."""

import hashlib
import math

from app.rag.keyword import tokenize


class FakeEmbedder:
    name = "fake-embedder"

    def __init__(self) -> None:
        self.fail = False

    def ready(self) -> bool:
        return True

    def encode(self, texts: list[str]) -> list[list[float]]:
        if self.fail:
            raise RuntimeError("encoding failed")
        vectors = []
        for text in texts:
            vector = [0.01] * 64
            for token in tokenize(text):
                vector[hashlib.sha256(token.encode()).digest()[0] % 64] += 1.0
            length = math.sqrt(sum(v * v for v in vector))
            vectors.append([v / length for v in vector])
        return vectors

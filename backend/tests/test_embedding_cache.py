from pathlib import Path

import pytest

from app.rag.embedding_cache import CacheError, EmbeddingCache, text_hash


def stored(cache: EmbeddingCache, *texts: str) -> set[str]:
    return set(cache.get("m", [text_hash(t) for t in texts]))


def test_vectors_survive_while_any_project_uses_them(tmp_path: Path) -> None:
    cache = EmbeddingCache(tmp_path / "cache.sqlite3")
    a, b = text_hash("a"), text_hash("b")
    cache.save("p1", "m", [a, b, a], {a: [0.5, 0.25], b: [1.0, 0.0]})
    cache.save("p2", "m", [a], {})

    assert cache.get("m", [a]) == {a: [0.5, 0.25]}
    assert cache.get("other-model", [a, b]) == {}

    cache.forget("p1")
    assert stored(cache, "a", "b") == {a}
    cache.forget("p2")
    assert stored(cache, "a", "b") == set()


def test_reindexing_drops_vectors_no_longer_used(tmp_path: Path) -> None:
    cache = EmbeddingCache(tmp_path / "cache.sqlite3")
    a, b = text_hash("a"), text_hash("b")
    cache.save("p", "m", [a], {a: [1.0]})
    cache.save("p", "m", [b], {b: [2.0]})

    assert stored(cache, "a", "b") == {b}


def test_damaged_cache_raises_then_resets(tmp_path: Path) -> None:
    path = tmp_path / "cache.sqlite3"
    path.write_bytes(b"this is not a database" * 100)
    cache = EmbeddingCache(path)

    with pytest.raises(CacheError):
        cache.get("m", [text_hash("a")])
    cache.reset()
    assert cache.get("m", [text_hash("a")]) == {}

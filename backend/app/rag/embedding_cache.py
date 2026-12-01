"""Remember vectors, so unchanged text is not embedded twice.

A vector is found by the model's name and a hash of the exact text that was
embedded. A new upload of a changed project therefore only embeds the chunks
that differ. Each project records which vectors it uses; vectors that no
project uses are removed.

The cache is disposable: if it cannot be read, everything is embedded again.
"""

import hashlib
import sqlite3
from array import array
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS vectors (
    model TEXT NOT NULL, hash TEXT NOT NULL, vector BLOB NOT NULL,
    PRIMARY KEY (model, hash));
CREATE TABLE IF NOT EXISTS usage (
    project TEXT NOT NULL, model TEXT NOT NULL, hash TEXT NOT NULL,
    PRIMARY KEY (project, model, hash));
CREATE INDEX IF NOT EXISTS usage_vector ON usage (model, hash);
"""
_PRUNE = """
DELETE FROM vectors WHERE NOT EXISTS (
    SELECT 1 FROM usage
    WHERE usage.model = vectors.model AND usage.hash = vectors.hash)
"""


class CacheError(Exception):
    pass


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


class EmbeddingCache:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.path, timeout=30)
            try:
                connection.executescript(_SCHEMA)
                with connection:  # commits, or rolls back on error
                    yield connection
            finally:
                connection.close()  # Windows cannot delete an open file
        except (sqlite3.Error, OSError) as error:
            raise CacheError(str(error)) from error

    def get(self, model: str, hashes: list[str]) -> dict[str, list[float]]:
        found: dict[str, list[float]] = {}
        with self._open() as connection:
            for key in set(hashes):
                row = connection.execute(
                    "SELECT vector FROM vectors WHERE model = ? AND hash = ?",
                    (model, key)).fetchone()
                if row is None or not row[0] or len(row[0]) % 4:
                    continue  # missing or damaged: embed again
                values = array("f")
                values.frombytes(row[0])
                found[key] = values.tolist()
        return found

    def save(
        self, project: str, model: str, hashes: list[str],
        new: dict[str, list[float]],
    ) -> None:
        """Store new vectors and record everything the project now uses."""
        with self._open() as connection:
            connection.executemany(
                "INSERT OR REPLACE INTO vectors VALUES (?, ?, ?)",
                [(model, key, array("f", vector).tobytes())
                 for key, vector in new.items()])
            connection.execute("DELETE FROM usage WHERE project = ?", (project,))
            connection.executemany(
                "INSERT OR IGNORE INTO usage VALUES (?, ?, ?)",
                [(project, model, key) for key in hashes])
            connection.execute(_PRUNE)

    def forget(self, project: str) -> None:
        if not self.path.is_file():
            return
        with self._open() as connection:
            connection.execute("PRAGMA secure_delete = ON")
            connection.execute("DELETE FROM usage WHERE project = ?", (project,))
            connection.execute(_PRUNE)

    def reset(self) -> None:
        """Delete a damaged cache so it can be built again."""
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass

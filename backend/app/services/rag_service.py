"""Index a project for retrieval and search the index."""

import os
import threading
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from app.rag.chunker import chunk_file, embedding_text
from app.rag.embedder import Embedder
from app.rag.embedding_cache import CacheError, EmbeddingCache, text_hash
from app.rag.graph_retriever import GraphRetriever
from app.rag.keyword import KeywordIndex
from app.rag.models import (
    Chunk, ChunkSet, IndexManifest, IndexStatus, Mode, SearchResult,
)
from app.rag.retriever import Retriever
from app.rag.vector_store import VectorStore, VectorsMissingError
from app.services.graph_service import GraphService
from app.utils.file_filters import decode_text
from app.utils.security import UnsafePathError, resolve_inside

_MANIFEST = "rag.json"
_CHUNKS = "chunks.json"
_EMBED_BATCH = 64
# One indexing or search at a time: the index must not change while it is read.
_lock = threading.RLock()
# The loaded search structures of recently searched projects.
_Loaded = tuple[list[Chunk], KeywordIndex, GraphRetriever]
_cache: OrderedDict[tuple, _Loaded] = OrderedDict()
_CACHED_PROJECTS = 2


class IndexNotFoundError(Exception):
    pass


class OutdatedIndexError(Exception):
    pass


class EmptyIndexError(Exception):
    pass


class RagService:
    def __init__(self, graphs: GraphService, embedder: Embedder) -> None:
        self.graphs = graphs
        self.analysis = graphs.analysis
        self.projects = graphs.projects
        self.settings = self.projects.settings
        self.embedder = embedder
        self.store = VectorStore(self.settings.vector_dir)
        self.cache = EmbeddingCache(self.settings.embedding_cache_file)

    def index(self, project_id: str) -> IndexManifest:
        with _lock:
            detail = self.projects.get(project_id)
            graph = self.graphs.queries(detail.id).data
            analysis = {f.path: f for f in self.analysis.load(detail.id).files}
            folder = self.projects.projects_dir / detail.id
            chunks: list[Chunk] = []
            warnings: list[str] = []
            files_indexed = cut_short = left_out = 0
            for entry in detail.files:
                if len(chunks) >= self.settings.max_chunks:
                    left_out += 1
                    continue
                try:
                    path = resolve_inside(folder / "files", entry.path)
                    source = decode_text(path.read_bytes())
                except (OSError, UnsafePathError):
                    source = None
                if source is None:
                    warnings.append(f"Could not read {entry.path}")
                    continue
                found, cut = chunk_file(
                    entry.path, entry.language, source, analysis.get(entry.path),
                    self.settings.max_chunk_chars)
                room = self.settings.max_chunks - len(chunks)
                cut_short += cut or len(found) > room
                chunks.extend(found[:room])
                files_indexed += bool(found)
            if cut_short:
                warnings.append(f"{cut_short} files were only partly indexed (size limit).")
            if left_out:
                warnings.append(f"{left_out} files were not indexed: the project "
                                "reached the chunk limit.")
            if not chunks:
                raise EmptyIndexError(detail.id)

            # Embed before touching the old index, so a failure here keeps it.
            vectors, reused = self._embed(detail.id, chunks, warnings)

            (folder / _MANIFEST).unlink(missing_ok=True)
            self.store.replace(detail.id, [c.id for c in chunks], vectors)
            _write(folder / _CHUNKS, ChunkSet(chunks=chunks).model_dump_json())
            manifest = IndexManifest(
                project_id=detail.id, built_at=datetime.now(timezone.utc),
                graph_built_at=graph.built_at, model=self.embedder.name,
                chunk_count=len(chunks), files_indexed=files_indexed,
                reused_chunks=reused, embedded_chunks=len(chunks) - reused,
                warnings=warnings[:50])
            _write(folder / _MANIFEST, manifest.model_dump_json(indent=2))
            return manifest

    def _embed(
        self, project_id: str, chunks: list[Chunk], warnings: list[str],
    ) -> tuple[list[list[float]], int]:
        """One vector per chunk, and how many came from the cache."""
        texts = [embedding_text(c) for c in chunks]
        hashes = [text_hash(t) for t in texts]
        try:
            known = self.cache.get(self.embedder.name, hashes)
        except CacheError:
            self.cache.reset()
            known = {}
            warnings.append("The embedding cache could not be read; it was reset.")
        reused = sum(key in known for key in hashes)
        # Identical texts are embedded once.
        missing = {key: text for key, text in zip(hashes, texts) if key not in known}
        keys = list(missing)
        new: dict[str, list[float]] = {}
        for start in range(0, len(keys), _EMBED_BATCH):
            batch = keys[start:start + _EMBED_BATCH]
            encoded = self.embedder.encode([missing[key] for key in batch])
            new.update(zip(batch, encoded))
        try:
            self.cache.save(project_id, self.embedder.name, hashes, new)
        except CacheError:
            warnings.append("The embedding cache could not be saved.")
        known.update(new)
        return [known[key] for key in hashes], reused

    def _manifest(self, folder: Path) -> IndexManifest:
        try:
            return IndexManifest.model_validate_json(
                (folder / _MANIFEST).read_text("utf-8"))
        except (FileNotFoundError, ValidationError) as error:
            raise IndexNotFoundError(folder.name) from error

    def status(self, project_id: str) -> IndexStatus:
        detail = self.projects.get(project_id)
        folder = self.projects.projects_dir / detail.id
        try:
            manifest = self._manifest(folder)
        except IndexNotFoundError:
            return IndexStatus(indexed=False)
        graph_file = folder / "graph.json"
        current = (graph_file.is_file() and manifest.model == self.embedder.name
                   and self.graphs.queries(detail.id).data.built_at
                   == manifest.graph_built_at)
        return IndexStatus(indexed=True, current=current, manifest=manifest)

    def search(self, project_id: str, query: str, mode: Mode, limit: int) -> SearchResult:
        with _lock:
            detail = self.projects.get(project_id)
            folder = self.projects.projects_dir / detail.id
            manifest = self._manifest(folder)
            chunks, keywords, graph = self._load(detail.id, manifest)

            def semantic(text: str, count: int) -> list[tuple[str, float]]:
                vector = self.embedder.encode([text])[0]
                try:
                    return self.store.query(detail.id, vector, min(count, len(chunks)))
                except VectorsMissingError as error:
                    raise IndexNotFoundError(detail.id) from error

            retriever = Retriever(chunks, keywords, graph, semantic)
            return retriever.search(query, mode, limit)

    def evidence(self, project_id: str) -> tuple[list[Chunk], GraphRetriever]:
        """The current index's chunks, and the graph that links them."""
        with _lock:
            detail = self.projects.get(project_id)
            manifest = self._manifest(self.projects.projects_dir / detail.id)
            chunks, _, graph = self._load(detail.id, manifest)
            return chunks, graph

    def _load(self, project_id: str, manifest: IndexManifest) -> _Loaded:
        folder = self.projects.projects_dir / project_id
        graph_file = folder / "graph.json"
        stamp = graph_file.stat().st_mtime_ns if graph_file.is_file() else None
        key = (str(folder), manifest.built_at, manifest.model, stamp)
        if manifest.model != self.embedder.name:
            raise OutdatedIndexError(project_id)
        if stamp is not None and key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
        queries = self.graphs.queries(project_id)
        if queries.data.built_at != manifest.graph_built_at:
            raise OutdatedIndexError(project_id)
        try:
            chunks = ChunkSet.model_validate_json(
                (folder / _CHUNKS).read_text("utf-8")).chunks
        except (FileNotFoundError, ValidationError) as error:
            raise IndexNotFoundError(project_id) from error
        loaded = (chunks, KeywordIndex([(c.id, embedding_text(c)) for c in chunks]),
                  GraphRetriever(queries, chunks))
        _cache[key] = loaded
        while len(_cache) > _CACHED_PROJECTS:
            _cache.popitem(last=False)
        return loaded

    def forget(self, project_id: str) -> None:
        """Remove a project's vectors (its other files go with the project)."""
        with _lock:
            detail = self.projects.get(project_id)
            folder = str(self.projects.projects_dir / detail.id)
            for key in [k for k in _cache if k[0] == folder]:
                del _cache[key]
            if self.settings.vector_dir.is_dir():
                self.store.delete(detail.id)
            try:
                self.cache.forget(detail.id)
            except CacheError:
                self.cache.reset()  # never keep vectors of a deleted project


def _write(target: Path, content: str) -> None:
    temporary = target.with_name(f"{target.stem}-{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(content, encoding="utf-8")
        os.replace(temporary, target)  # readers never see half a file
    finally:
        temporary.unlink(missing_ok=True)

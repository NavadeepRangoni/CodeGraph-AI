"""Store and search vectors with ChromaDB, one collection per project."""

import threading
from pathlib import Path

_clients: dict[str, object] = {}
_lock = threading.Lock()


class VectorsMissingError(Exception):
    pass


class VectorStore:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def _client(self):
        key = str(self.folder.resolve())
        with _lock:
            if key not in _clients:
                import chromadb
                from chromadb.config import Settings as ChromaSettings

                self.folder.mkdir(parents=True, exist_ok=True)
                _clients[key] = chromadb.PersistentClient(
                    path=key, settings=ChromaSettings(anonymized_telemetry=False))
            return _clients[key]

    @staticmethod
    def _name(project_id: str) -> str:
        return f"project_{project_id}"

    def delete(self, project_id: str) -> None:
        client = self._client()
        name = self._name(project_id)
        if name in {collection.name for collection in client.list_collections()}:
            client.delete_collection(name)

    def replace(
        self, project_id: str, ids: list[str], vectors: list[list[float]]
    ) -> None:
        self.delete(project_id)
        client = self._client()
        # embedding_function=None: we supply vectors, so Chroma never downloads
        # its own default model.
        collection = client.create_collection(
            self._name(project_id), embedding_function=None,
            configuration={"hnsw": {"space": "cosine"}})
        size = client.get_max_batch_size()
        for start in range(0, len(ids), size):
            collection.add(
                ids=ids[start:start + size], embeddings=vectors[start:start + size])

    def query(
        self, project_id: str, vector: list[float], count: int
    ) -> list[tuple[str, float]]:
        """Return (chunk id, cosine similarity), most similar first."""
        client = self._client()
        from chromadb.errors import NotFoundError

        try:
            collection = client.get_collection(
                self._name(project_id), embedding_function=None)
        except NotFoundError as error:
            raise VectorsMissingError(project_id) from error
        found = collection.query(
            query_embeddings=[vector], n_results=count, include=["distances"])
        return [(chunk_id, 1.0 - distance) for chunk_id, distance
                in zip(found["ids"][0], found["distances"][0])]

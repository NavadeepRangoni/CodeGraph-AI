"""Turn text into vectors with a locally stored Sentence Transformers model."""

import os
import threading
from pathlib import Path
from typing import Protocol

MODEL_REPOSITORY = "sentence-transformers/all-MiniLM-L6-v2"
# A fixed revision: the download cannot silently change.
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MODEL_FILES = (
    "config.json", "config_sentence_transformers.json", "model.safetensors",
    "modules.json", "sentence_bert_config.json", "special_tokens_map.json",
    "tokenizer.json", "tokenizer_config.json", "vocab.txt", "1_Pooling/config.json",
)


class ModelUnavailableError(Exception):
    pass


class Embedder(Protocol):
    name: str

    def ready(self) -> bool: ...

    def encode(self, texts: list[str]) -> list[list[float]]: ...


def missing_files(folder: Path) -> list[str]:
    return [name for name in MODEL_FILES if not (folder / name).is_file()]


def use_local_cache(models_dir: Path) -> None:
    """Keep Hugging Face files inside the project. Call before importing it."""
    os.environ.setdefault("HF_HOME", str(models_dir / "hf-cache"))
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


class SentenceTransformerEmbedder:
    """Loads the model on first use. It never downloads anything."""

    name = f"all-MiniLM-L6-v2@{MODEL_REVISION[:8]}"

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._model = None
        self._lock = threading.Lock()

    def ready(self) -> bool:
        return not missing_files(self.folder)

    def _load(self):
        if self._model is not None:
            return self._model
        if not self.ready():
            raise ModelUnavailableError(
                "The embedding model is not downloaded. In the backend folder run: "
                "python -m app.rag.download_model")
        use_local_cache(self.folder.parent)
        try:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(
                str(self.folder), device="cpu", local_files_only=True,
                trust_remote_code=False, model_kwargs={"use_safetensors": True})
        except (ImportError, OSError, ValueError, RuntimeError) as error:
            raise ModelUnavailableError(
                f"The embedding model could not be loaded: {error}") from error
        return self._model

    def encode(self, texts: list[str]) -> list[list[float]]:
        with self._lock:
            model = self._load()
            vectors = model.encode(
                texts, batch_size=32, normalize_embeddings=True,
                convert_to_numpy=True, show_progress_bar=False)
        return vectors.tolist()

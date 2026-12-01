"""Application settings.

Every value has a safe default and can be overridden with an environment
variable that starts with ``CODEGRAPH_`` (for example ``CODEGRAPH_APP_NAME``).
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

MIB = 1024 * 1024
# backend/app/config.py -> the project root is two levels above "app".
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Typed, validated configuration for the backend."""

    model_config = SettingsConfigDict(env_prefix="CODEGRAPH_")

    app_name: str = "CodeGraph AI"
    app_version: str = "0.9.0"
    # Host header values the API accepts. Anything else is rejected, which
    # blocks DNS-rebinding attacks against a server running on your machine.
    allowed_hosts: list[str] = ["127.0.0.1", "localhost"]
    # Browser origins allowed to send state-changing requests (POST, DELETE).
    allowed_origins: list[str] = [
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ]

    # All generated data lives here (inside the project, so on drive D:).
    storage_dir: Path = PROJECT_ROOT / "storage"

    # The built frontend, served by the backend when present.
    frontend_dir: Path = PROJECT_ROOT / "frontend" / "dist"

    # Ingestion limits.
    max_upload_bytes: int = 100 * MIB  # whole HTTP request body
    max_archive_entries: int = 50_000  # entries listed in a ZIP / folder files
    max_total_bytes: int = 300 * MIB  # accepted files after decompression
    max_file_bytes: int = 1 * MIB  # one source file
    max_read_bytes: int = 600 * MIB  # everything decompressed, kept or not
    max_manifests: int = 50  # dependency files examined per project
    max_packages_per_manifest: int = 500
    max_compression_ratio: int = 200  # guards against ZIP bombs
    max_path_length: int = 170  # lowered further on Windows if the root is long
    max_path_depth: int = 30

    # Analysis limits.
    max_analysis_bytes: int = 40 * MIB  # total source parsed per project
    parse_timeout_seconds: float = 20.0  # per file
    max_analysis_seconds: float = 300.0  # whole project
    max_analysis_items: int = 150_000  # extracted facts per project

    # Retrieval limits.
    max_chunk_chars: int = 700  # the embedding model reads about 256 tokens
    max_chunks: int = 20_000  # per project

    # Language model (Ollama, on this computer).
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5-coder:1.5b"
    llm_context_tokens: int = 8192
    llm_answer_tokens: int = 700
    llm_timeout_seconds: float = 600.0
    max_context_chars: int = 14_000  # code and relationships given to the model

    @property
    def embedding_model_dir(self) -> Path:
        return self.storage_dir / "models" / "all-MiniLM-L6-v2"

    @property
    def vector_dir(self) -> Path:
        return self.storage_dir / "chroma"

    @property
    def embedding_cache_file(self) -> Path:
        return self.storage_dir / "embedding-cache.sqlite3"


@lru_cache
def get_settings() -> Settings:
    """Build the settings once and reuse the same object afterwards."""
    return Settings()

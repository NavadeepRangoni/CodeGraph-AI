"""Data shapes for indexing and retrieval."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.graph.models import EdgeType, Status

Mode = Literal["semantic", "keyword", "graph", "hybrid"]
Method = Literal["semantic", "keyword", "graph"]


class Chunk(BaseModel):
    """A piece of one file, small enough to embed. Lines are 1-based."""

    id: str
    path: str
    language: str | None
    kind: Literal["function", "method", "class", "block", "text"]
    symbol: str | None = None
    node_id: str  # the graph node this text belongs to
    start_line: int
    end_line: int
    text: str


class ChunkSet(BaseModel):
    chunks: list[Chunk]


class IndexManifest(BaseModel):
    """Written last, so its presence means the index is complete."""

    project_id: str
    built_at: datetime
    graph_built_at: datetime
    model: str
    chunk_count: int
    files_indexed: int
    # How many chunks reused a cached vector, and how many did not.
    reused_chunks: int = 0
    embedded_chunks: int = 0
    warnings: list[str] = []


class IndexStatus(BaseModel):
    indexed: bool
    current: bool = False  # False when the graph or model changed afterwards
    manifest: IndexManifest | None = None


class Relationship(BaseModel):
    """A graph edge that graph retrieval followed. Status is never upgraded."""

    source: str
    target: str
    type: EdgeType
    status: Status
    source_file: str | None
    line: int | None


class Hit(BaseModel):
    chunk: Chunk
    score: float  # for ordering only; scales differ between modes
    found_by: list[Method]
    similarity: float | None = None  # cosine similarity, when found semantically
    reasons: list[str]
    # Weakest relationship on the graph path that led here. None when no
    # relationship was followed (the name or text matched directly).
    path_status: Status | None = None


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    mode: Mode = "hybrid"
    limit: int = Field(default=8, ge=1, le=30)


class SearchResult(BaseModel):
    query: str
    mode: Mode
    hits: list[Hit]
    relationships: list[Relationship] = []
    warnings: list[str] = []

"""Data shapes shared by ingestion, the service layer and the API."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class SkippedItem(BaseModel):
    """A file or folder that was deliberately not stored, and why."""

    path: str
    reason: str


class SkipReport(BaseModel):
    total: int = 0
    by_reason: dict[str, int] = {}
    # Only the first few hundred are listed; the counts above are complete.
    items: list[SkippedItem] = []


class FileEntry(BaseModel):
    path: str  # relative, always with forward slashes
    size: int
    language: str | None  # None means "unsupported or unknown"
    lines: int
    is_config: bool


class Detection(BaseModel):
    """A framework or library, with the manifest that declares it."""

    name: str
    category: Literal["framework", "library"]
    package: str
    evidence_file: str


class ProjectSummary(BaseModel):
    id: str
    name: str
    source: Literal["zip", "folder"]
    created_at: datetime
    file_count: int
    total_bytes: int
    languages: dict[str, int]  # language -> number of files


class ProjectDetail(ProjectSummary):
    frameworks: list[Detection]
    dependencies: dict[str, list[str]]  # manifest path -> declared packages
    config_files: list[str]
    warnings: list[str]
    skipped: SkipReport
    files: list[FileEntry]


class FileContent(BaseModel):
    """A stored file for preview, with likely secrets masked."""

    path: str
    language: str | None
    content: str


class TreeNode(BaseModel):
    name: str
    path: str
    type: Literal["folder", "file"]
    language: str | None = None
    size: int | None = None
    children: list["TreeNode"] = []

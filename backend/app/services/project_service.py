"""Create, store, list and delete projects.

Layout on disk:  storage/projects/<id>/files/...   accepted source files
                 storage/projects/<id>/project.json
                 storage/staging/<id>/             imports still in progress
"""

import re
import shutil
import uuid
from collections import Counter
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from typing import Literal

from pydantic import ValidationError

from app.config import Settings
from app.ingestion.file_scanner import build_tree, scan_files
from app.ingestion.framework_detector import detect_frameworks
from app.ingestion.importer import IngestionError, ProjectImporter
from app.models import FileContent, ProjectDetail, ProjectSummary, TreeNode
from app.rag.redaction import CODE_LANGUAGES, redact
from app.utils.file_filters import decode_text
from app.utils.security import UnsafePathError, resolve_inside

_ID = re.compile(r"[0-9a-f]{32}")


class ProjectNotFoundError(Exception):
    pass


class FileNotInProjectError(Exception):
    pass


class ProjectService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.projects_dir = settings.storage_dir / "projects"

    def create(
        self,
        name: str,
        source: Literal["zip", "folder"],
        load: Callable[[ProjectImporter], None],
    ) -> ProjectDetail:
        """Import files into a staging folder, then publish it in one rename.

        A failed import leaves nothing behind.
        """
        project_id = uuid.uuid4().hex
        staging = self.settings.storage_dir / "staging" / project_id
        files_dir = staging / "files"
        files_dir.mkdir(parents=True)
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        try:
            importer = ProjectImporter(files_dir, self.settings)
            load(importer)
            if importer.accepted_count == 0:
                reasons = ", ".join(sorted(importer.skipped.by_reason)) or "empty upload"
                raise IngestionError(f"No indexable files were found ({reasons}).")
            files = scan_files(files_dir)
            frameworks, dependencies, warnings = detect_frameworks(
                files_dir,
                [entry.path for entry in files],
                self.settings.max_manifests,
                self.settings.max_packages_per_manifest,
            )
            detail = ProjectDetail(
                id=project_id,
                name=_clean_name(name),
                source=source,
                created_at=datetime.now(timezone.utc),
                file_count=len(files),
                total_bytes=sum(entry.size for entry in files),
                languages=dict(Counter(e.language for e in files if e.language)),
                frameworks=frameworks,
                dependencies=dependencies,
                config_files=[e.path for e in files if e.is_config],
                warnings=warnings,
                skipped=importer.skipped,
                files=files,
            )
            (staging / "project.json").write_text(
                detail.model_dump_json(indent=2), encoding="utf-8"
            )
            staging.rename(self.projects_dir / project_id)
            return detail
        finally:
            # After a successful rename the staging path no longer exists.
            shutil.rmtree(staging, ignore_errors=True)

    def get(self, project_id: str) -> ProjectDetail:
        # The id becomes part of a path, so only the exact format is allowed.
        if not _ID.fullmatch(project_id):
            raise ProjectNotFoundError(project_id)
        metadata = self.projects_dir / project_id / "project.json"
        try:
            return ProjectDetail.model_validate_json(metadata.read_text("utf-8"))
        except (FileNotFoundError, ValidationError) as error:
            raise ProjectNotFoundError(project_id) from error

    def list_projects(self) -> list[ProjectSummary]:
        if not self.projects_dir.is_dir():
            return []
        found = []
        for folder in self.projects_dir.iterdir():
            try:
                detail = self.get(folder.name)
            except ProjectNotFoundError:
                continue  # damaged projects
            found.append(
                ProjectSummary(**detail.model_dump(include=set(ProjectSummary.model_fields)))
            )
        return sorted(found, key=lambda p: p.created_at, reverse=True)

    def tree(self, project_id: str) -> TreeNode:
        detail = self.get(project_id)
        return build_tree(detail.name, detail.files)

    def read_file(self, project_id: str, path: str) -> FileContent:
        detail = self.get(project_id)
        # Only exact names recorded at import can be read.
        entry = next((e for e in detail.files if e.path == path), None)
        if entry is None:
            raise FileNotInProjectError(path)
        try:
            data = resolve_inside(
                self.projects_dir / detail.id / "files", entry.path).read_bytes()
        except (OSError, UnsafePathError) as error:
            raise FileNotInProjectError(path) from error
        text = decode_text(data)
        if text is None:
            raise FileNotInProjectError(path)
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        return FileContent(
            path=entry.path, language=entry.language,
            content=redact(text, entry.language in CODE_LANGUAGES))

    def raw_files(self, project_id: str) -> Iterator[tuple[str, bytes]]:
        """Each stored file's path and bytes, for reports. Never executed."""
        detail = self.get(project_id)
        folder = self.projects_dir / detail.id / "files"
        for entry in detail.files:
            try:
                yield entry.path, resolve_inside(folder, entry.path).read_bytes()
            except (OSError, UnsafePathError):
                continue

    def delete(self, project_id: str) -> None:
        self.get(project_id)  # validates the id and existence
        shutil.rmtree(self.projects_dir / project_id)


def _clean_name(name: str) -> str:
    """A display label only; it is never used to build a path."""
    cleaned = "".join(ch for ch in name if ch.isprintable()).strip()
    return cleaned[:100] or "Untitled project"

"""Analyse a stored project and save the results beside it."""

import os
import time
import uuid
from collections import Counter
from datetime import datetime, timezone

from pydantic import ValidationError

from app.analysis.models import (
    SCHEMA_VERSION, AnalysisSummary, FileAnalysis, ProjectAnalysis,
)
from app.analysis.parser import ANALYZERS
from app.analysis.worker import IsolatedParser
from app.services.project_service import ProjectNotFoundError, ProjectService
from app.utils.file_filters import decode_text
from app.utils.security import UnsafePathError, resolve_inside

_COUNTED = ("imports", "exports", "symbols", "calls", "ui_events", "routes",
            "requests", "signals")


class AnalysisNotFoundError(Exception):
    pass


class AnalysisService:
    def __init__(self, projects: ProjectService) -> None:
        self.projects = projects
        self.settings = projects.settings

    def analyze(self, project_id: str) -> AnalysisSummary:
        detail = self.projects.get(project_id)
        folder = self.projects.projects_dir / detail.id
        results: list[FileAnalysis] = []
        unsupported: Counter[str] = Counter()
        warnings: list[str] = []
        budget = self.settings.max_analysis_bytes
        over_budget = 0
        items = 0
        deadline = time.monotonic() + self.settings.max_analysis_seconds
        with IsolatedParser(self.settings.parse_timeout_seconds) as parser:
            for entry in detail.files:
                if entry.language not in ANALYZERS:
                    unsupported[entry.language or "unknown"] += 1
                    continue
                if (
                    entry.size > budget
                    or items >= self.settings.max_analysis_items
                    or time.monotonic() >= deadline
                ):
                    over_budget += 1
                    continue
                try:
                    path = resolve_inside(folder / "files", entry.path)
                    source = decode_text(path.read_bytes())
                except (OSError, UnsafePathError):
                    source = None
                if source is None:
                    warnings.append(f"Could not read {entry.path}")
                    continue
                budget -= entry.size
                result = parser.parse(entry.path, entry.language, source)
                items += sum(len(getattr(result, name)) for name in _COUNTED)
                results.append(result)
        if over_budget:
            warnings.append(
                f"{over_budget} files were not analysed: a size, result or time "
                "limit was reached.")
        totals = {name: sum(len(getattr(r, name)) for r in results) for name in _COUNTED}
        analysis = ProjectAnalysis(
            project_id=detail.id, schema_version=SCHEMA_VERSION,
            analyzed_at=datetime.now(timezone.utc),
            files_analyzed=len(results),
            status_counts=dict(Counter(r.status for r in results)),
            totals=totals, unsupported=dict(unsupported), warnings=warnings,
            files=results,
        )
        # Write a temporary file, then swap it in, so readers never see half.
        temporary = folder / f"analysis-{uuid.uuid4().hex}.tmp"
        try:
            temporary.write_text(analysis.model_dump_json(), encoding="utf-8")
            os.replace(temporary, folder / "analysis.json")
            # A graph built from the previous results is now out of date.
            (folder / "graph.json").unlink(missing_ok=True)
        except FileNotFoundError as error:  # deleted while being analysed
            raise ProjectNotFoundError(project_id) from error
        finally:
            temporary.unlink(missing_ok=True)
        return AnalysisSummary(**analysis.model_dump(exclude={"files"}))

    def load(self, project_id: str) -> ProjectAnalysis:
        detail = self.projects.get(project_id)
        path = self.projects.projects_dir / detail.id / "analysis.json"
        try:
            return ProjectAnalysis.model_validate_json(path.read_text("utf-8"))
        except (FileNotFoundError, ValidationError) as error:
            raise AnalysisNotFoundError(project_id) from error

    def load_file(self, project_id: str, file_path: str) -> FileAnalysis:
        for result in self.load(project_id).files:
            if result.path == file_path:
                return result
        raise AnalysisNotFoundError(file_path)

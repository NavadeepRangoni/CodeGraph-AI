"""Gathers results for one file and enforces size limits."""

from pydantic import BaseModel

from app.analysis.models import FileAnalysis
from app.analysis.text import clip

__all__ = ["MAX_ITEMS", "add", "clip", "finish"]
MAX_ITEMS = 3000


def add(result: FileAnalysis, bucket: str, item: BaseModel) -> None:
    items = getattr(result, bucket)
    if len(items) < MAX_ITEMS:
        items.append(item)
    else:
        result.truncated = True


def finish(result: FileAnalysis) -> FileAnalysis:
    """Order every list by line number so output is stable and readable."""
    for bucket in ("imports", "exports", "symbols", "calls", "ui_events",
                   "routes", "router_mounts", "requests", "signals"):
        getattr(result, bucket).sort(key=lambda item: item.line)
    return result

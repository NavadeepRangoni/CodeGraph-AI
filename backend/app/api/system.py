"""Is everything the application needs available?"""

import shutil
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.dependencies import EmbedderDep, ModelDep
from app.config import Settings, get_settings

router = APIRouter(tags=["system"])

_LOW_DISK_BYTES = 1024**3


class Check(BaseModel):
    name: str
    ready: bool
    detail: str


class SystemStatus(BaseModel):
    version: str
    ready: bool  # every check passed
    checks: list[Check]


@router.get("/system/status", response_model=SystemStatus)
def system_status(
    embedder: EmbedderDep, model: ModelDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> SystemStatus:
    found = embedder.ready()
    llm = model.status()
    existing = next(
        (p for p in (settings.storage_dir, *settings.storage_dir.parents) if p.exists()))
    free = shutil.disk_usage(existing).free
    checks = [
        Check(name="Embedding model", ready=found, detail=(
            "Ready." if found else
            "Not downloaded. Needed for search and questions: in the backend folder "
            "run python -m app.rag.download_model")),
        Check(name="Language model", ready=llm.reachable and llm.installed,
              detail=f"{llm.model}: {llm.message}"),
        Check(name="Disk space", ready=free >= _LOW_DISK_BYTES,
              detail=f"{free / 1024**3:.1f} GB free where projects are stored."),
    ]
    return SystemStatus(
        version=settings.app_version, ready=all(c.ready for c in checks), checks=checks)

"""Health-check endpoint: proves the API process is running and reachable."""

import platform
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.config import Settings, get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """Shape of the JSON returned by ``GET /api/health``."""

    status: Literal["ok"]
    app_name: str
    version: str
    python_version: str
    timestamp: datetime


@router.get("/health", response_model=HealthResponse)
def read_health(
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthResponse:
    """Report that the backend is alive, with basic version information."""
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version=settings.app_version,
        python_version=platform.python_version(),
        timestamp=datetime.now(timezone.utc),
    )

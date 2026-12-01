"""Advanced reports: impact, unused code, ML pipeline, architecture, compare."""

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from app.advanced.compare import Comparison
from app.advanced.impact import Impact
from app.advanced.ml import Pipeline
from app.advanced.unused import UnusedReport
from app.api.dependencies import InsightDep

router = APIRouter(prefix="/projects/{project_id}", tags=["insights"])


# Node ids contain slashes, so they are passed as query parameters.
@router.get("/impact", response_model=Impact)
def impact(project_id: str, node: str, service: InsightDep) -> Impact:
    return service.impact(project_id, node)


@router.get("/unused", response_model=UnusedReport)
def unused_code(project_id: str, service: InsightDep) -> UnusedReport:
    return service.unused(project_id)


@router.get("/ml-pipeline", response_model=Pipeline)
def ml_pipeline(project_id: str, service: InsightDep) -> Pipeline:
    return service.ml_pipeline(project_id)


@router.get("/architecture", response_class=PlainTextResponse)
def architecture(project_id: str, service: InsightDep) -> PlainTextResponse:
    return PlainTextResponse(
        service.architecture(project_id), media_type="text/markdown; charset=utf-8",
        headers={"X-Content-Type-Options": "nosniff"})


@router.get("/compare", response_model=Comparison)
def compare(project_id: str, other: str, service: InsightDep) -> Comparison:
    return service.compare(project_id, other)

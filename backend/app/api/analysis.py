"""Run code analysis and read its results."""

from fastapi import APIRouter

from app.analysis.models import AnalysisSummary, FileAnalysis, ProjectAnalysis
from app.api.dependencies import AnalysisDep

router = APIRouter(prefix="/projects/{project_id}", tags=["analysis"])


@router.post("/analyze", response_model=AnalysisSummary)
def analyze_project(project_id: str, service: AnalysisDep) -> AnalysisSummary:
    return service.analyze(project_id)


@router.get("/analysis", response_model=ProjectAnalysis)
def get_analysis(project_id: str, service: AnalysisDep) -> ProjectAnalysis:
    return service.load(project_id)


@router.get("/analysis/file", response_model=FileAnalysis)
def get_file_analysis(project_id: str, path: str, service: AnalysisDep) -> FileAnalysis:
    # "path" is only compared with stored names; it never touches the disk.
    return service.load_file(project_id, path)

"""Read and delete stored projects."""

from fastapi import APIRouter, Response

from app.api.dependencies import RagDep, ServiceDep
from app.models import FileContent, ProjectDetail, ProjectSummary, TreeNode

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=list[ProjectSummary])
def list_projects(service: ServiceDep) -> list[ProjectSummary]:
    return service.list_projects()


@router.get("/{project_id}", response_model=ProjectDetail)
def get_project(project_id: str, service: ServiceDep) -> ProjectDetail:
    return service.get(project_id)


@router.get("/{project_id}/tree", response_model=TreeNode)
def get_tree(project_id: str, service: ServiceDep) -> TreeNode:
    return service.tree(project_id)


# "path" is only compared with stored names.
@router.get("/{project_id}/file", response_model=FileContent)
def get_file(project_id: str, path: str, service: ServiceDep) -> FileContent:
    return service.read_file(project_id, path)


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: str, service: ServiceDep, rag: RagDep) -> Response:
    rag.forget(project_id)  # vectors live outside the project folder
    service.delete(project_id)
    return Response(status_code=204)

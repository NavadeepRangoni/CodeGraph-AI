"""Index a project and search it."""

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.dependencies import EmbedderDep, RagDep
from app.rag.models import IndexManifest, IndexStatus, SearchRequest, SearchResult

router = APIRouter(tags=["rag"])


class ModelStatus(BaseModel):
    name: str
    ready: bool


@router.get("/rag/model", response_model=ModelStatus)
def model_status(embedder: EmbedderDep) -> ModelStatus:
    return ModelStatus(name=embedder.name, ready=embedder.ready())


@router.post("/projects/{project_id}/index", response_model=IndexManifest)
def build_index(project_id: str, service: RagDep) -> IndexManifest:
    return service.index(project_id)


@router.get("/projects/{project_id}/index", response_model=IndexStatus)
def index_status(project_id: str, service: RagDep) -> IndexStatus:
    return service.status(project_id)


@router.post("/projects/{project_id}/search", response_model=SearchResult)
def search(project_id: str, request: SearchRequest, service: RagDep) -> SearchResult:
    return service.search(project_id, request.query, request.mode, request.limit)

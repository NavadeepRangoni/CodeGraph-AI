"""Questions and explanations."""

from dataclasses import asdict

from fastapi import APIRouter

from app.api.dependencies import LLMDep, ModelDep
from app.llm.models import Answer, AskRequest, ConnectionRequest, ExplainRequest

router = APIRouter(tags=["llm"])


@router.get("/llm/status")
def llm_status(model: ModelDep) -> dict[str, bool | str | list[str]]:
    return asdict(model.status())


@router.post("/projects/{project_id}/ask", response_model=Answer)
def ask(project_id: str, request: AskRequest, service: LLMDep) -> Answer:
    return service.ask(project_id, request.question, request.mode, request.limit,
                       request.preview)


@router.post("/projects/{project_id}/explain", response_model=Answer)
def explain(project_id: str, request: ExplainRequest, service: LLMDep) -> Answer:
    return service.explain(project_id, request.node_id, request.preview)


@router.post("/projects/{project_id}/explain/connection", response_model=Answer)
def explain_connection(
    project_id: str, request: ConnectionRequest, service: LLMDep
) -> Answer:
    return service.connection(project_id, request.source, request.target, request.preview)

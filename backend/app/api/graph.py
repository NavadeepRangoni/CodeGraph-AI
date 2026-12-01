"""Build and query the knowledge graph."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.dependencies import GraphDep
from app.graph.graph_queries import Cycle, NodeDetail, PathResult, Trace
from app.graph.models import EdgeType, Graph, Node, NodeType, Status

router = APIRouter(prefix="/projects/{project_id}/graph", tags=["graph"])


class BuildSummary(BaseModel):
    stats: dict[str, int]
    warnings: list[str]


@router.post("/build", response_model=BuildSummary)
def build_graph(project_id: str, service: GraphDep) -> BuildSummary:
    graph = service.build(project_id)
    return BuildSummary(stats=graph.stats, warnings=graph.warnings)


@router.get("", response_model=Graph)
def get_graph(
    project_id: str, service: GraphDep,
    level: Literal["full", "file"] = "full",
    edge_type: Annotated[list[EdgeType] | None, Query()] = None,
    status: Annotated[list[Status] | None, Query()] = None,
) -> Graph:
    return service.queries(project_id).view(
        level, set(edge_type or []), set(status or []))


# Node ids contain slashes, so they are passed as query parameters.
@router.get("/node", response_model=NodeDetail)
def get_node(project_id: str, id: str, service: GraphDep) -> NodeDetail:
    return service.queries(project_id).detail(id)


@router.get("/search", response_model=list[Node])
def search_nodes(
    project_id: str, service: GraphDep,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    type: NodeType | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[Node]:
    return service.queries(project_id).search(q, type, limit)


@router.get("/flow", response_model=Trace)
def trace_flow(
    project_id: str, start: str, service: GraphDep,
    depth: Annotated[int, Query(ge=1, le=25)] = 10,
    include_unresolved: bool = True,
) -> Trace:
    return service.queries(project_id).flow(start, depth, include_unresolved)


@router.get("/path", response_model=PathResult)
def find_path(
    project_id: str, source: str, target: str, service: GraphDep,
    include_unresolved: bool = False,
) -> PathResult:
    return service.queries(project_id).path(source, target, include_unresolved)


@router.get("/cycles", response_model=list[Cycle])
def circular_dependencies(project_id: str, service: GraphDep) -> list[Cycle]:
    return service.queries(project_id).cycles()

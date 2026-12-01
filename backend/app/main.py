"""FastAPI entry point. Run with: ``uvicorn app.main:app``."""

import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.advanced.impact import UnsupportedImpactError
from app.api import (
    analysis, graph, health, insights, llm, projects, rag, system, upload,
)
from app.api.middleware import RequestGuardMiddleware
from app.config import Settings, get_settings
from app.graph.graph_queries import NodeNotFoundError
from app.graph.graph_store import GraphNotFoundError
from app.ingestion.importer import IngestionError
from app.llm.ollama_client import LLMResponseError, LLMUnavailableError
from app.rag.embedder import ModelUnavailableError
from app.services.analysis_service import AnalysisNotFoundError
from app.services.graph_service import OutdatedAnalysisError
from app.services.llm_service import UnsupportedNodeError
from app.services.project_service import (
    FileNotInProjectError, ProjectNotFoundError,
)
from app.services.rag_service import (
    EmptyIndexError, IndexNotFoundError, OutdatedIndexError,
)
from app.web import serve_frontend


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and wire up the application."""
    active = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Large uploads are buffered in temporary files. Keep them inside the
        # project's storage folder rather than the system drive.
        temp_dir = active.storage_dir / "tmp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        previous = tempfile.tempdir
        tempfile.tempdir = str(temp_dir)
        try:
            yield
        finally:
            tempfile.tempdir = previous

    application = FastAPI(
        title=active.app_name, version=active.app_version, lifespan=lifespan
    )
    if settings is not None:
        application.dependency_overrides[get_settings] = lambda: settings

    # The middleware added last runs first: host check, then the other guards.
    application.add_middleware(RequestGuardMiddleware, settings=active)
    application.add_middleware(TrustedHostMiddleware, allowed_hosts=active.allowed_hosts)

    for module in (health, upload, projects, analysis, graph, insights, rag, llm, system):
        application.include_router(module.router, prefix="/api")

    @application.exception_handler(IngestionError)
    async def ingestion_failed(_: Request, error: IngestionError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, error.status_code)

    @application.exception_handler(ProjectNotFoundError)
    async def project_missing(_: Request, __: ProjectNotFoundError) -> JSONResponse:
        return JSONResponse({"detail": "Project not found."}, 404)

    @application.exception_handler(FileNotInProjectError)
    async def file_missing(_: Request, __: FileNotInProjectError) -> JSONResponse:
        return JSONResponse({"detail": "File not found in this project."}, 404)

    @application.exception_handler(AnalysisNotFoundError)
    async def analysis_missing(_: Request, __: AnalysisNotFoundError) -> JSONResponse:
        return JSONResponse({"detail": "No analysis found. Run analyze first."}, 404)

    @application.exception_handler(GraphNotFoundError)
    async def graph_missing(_: Request, __: GraphNotFoundError) -> JSONResponse:
        return JSONResponse({"detail": "No graph found. Build the graph first."}, 404)

    @application.exception_handler(NodeNotFoundError)
    async def node_missing(_: Request, __: NodeNotFoundError) -> JSONResponse:
        return JSONResponse({"detail": "Node not found."}, 404)

    @application.exception_handler(OutdatedAnalysisError)
    async def outdated(_: Request, __: OutdatedAnalysisError) -> JSONResponse:
        return JSONResponse({"detail": "The analysis is outdated. Run analyze again."}, 409)

    @application.exception_handler(ModelUnavailableError)
    async def model_missing(_: Request, error: ModelUnavailableError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 503)

    @application.exception_handler(IndexNotFoundError)
    async def index_missing(_: Request, __: IndexNotFoundError) -> JSONResponse:
        return JSONResponse({"detail": "No search index found. Index the project first."}, 404)

    @application.exception_handler(OutdatedIndexError)
    async def index_outdated(_: Request, __: OutdatedIndexError) -> JSONResponse:
        return JSONResponse({"detail": "The index is outdated. Index the project again."}, 409)

    @application.exception_handler(EmptyIndexError)
    async def index_empty(_: Request, __: EmptyIndexError) -> JSONResponse:
        return JSONResponse({"detail": "The project has no text to index."}, 422)

    @application.exception_handler(UnsupportedNodeError)
    async def unsupported_node(_: Request, __: UnsupportedNodeError) -> JSONResponse:
        return JSONResponse(
            {"detail": "Only files, classes, functions and endpoints can be explained."},
            422)

    @application.exception_handler(UnsupportedImpactError)
    async def unsupported_impact(_: Request, __: UnsupportedImpactError) -> JSONResponse:
        return JSONResponse(
            {"detail": "Impact cannot be analysed for this kind of node."}, 422)

    @application.exception_handler(LLMUnavailableError)
    async def llm_missing(_: Request, error: LLMUnavailableError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 503)

    @application.exception_handler(LLMResponseError)
    async def llm_failed(_: Request, error: LLMResponseError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 502)

    serve_frontend(application, active.frontend_dir)  # last: "/" matches anything
    return application


app = create_app()

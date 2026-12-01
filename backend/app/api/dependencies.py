"""Objects FastAPI injects into route functions."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends

from app.config import Settings, get_settings
from app.llm.ollama_client import OllamaClient
from app.rag.embedder import Embedder, SentenceTransformerEmbedder
from app.services.analysis_service import AnalysisService
from app.services.graph_service import GraphService
from app.services.insight_service import InsightService
from app.services.llm_service import LanguageModel, LLMService
from app.services.project_service import ProjectService
from app.services.rag_service import RagService


def get_project_service(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ProjectService:
    return ProjectService(settings)


ServiceDep = Annotated[ProjectService, Depends(get_project_service)]


def get_analysis_service(projects: ServiceDep) -> AnalysisService:
    return AnalysisService(projects)


AnalysisDep = Annotated[AnalysisService, Depends(get_analysis_service)]


def get_graph_service(analysis: AnalysisDep) -> GraphService:
    return GraphService(analysis)


GraphDep = Annotated[GraphService, Depends(get_graph_service)]


def get_insight_service(graphs: GraphDep) -> InsightService:
    return InsightService(graphs)


InsightDep = Annotated[InsightService, Depends(get_insight_service)]


@lru_cache
def _embedder(folder: Path) -> SentenceTransformerEmbedder:
    return SentenceTransformerEmbedder(folder)  # one loaded model per process


def get_embedder(settings: Annotated[Settings, Depends(get_settings)]) -> Embedder:
    return _embedder(settings.embedding_model_dir)


EmbedderDep = Annotated[Embedder, Depends(get_embedder)]


def get_rag_service(graphs: GraphDep, embedder: EmbedderDep) -> RagService:
    return RagService(graphs, embedder)


RagDep = Annotated[RagService, Depends(get_rag_service)]


def get_language_model(
    settings: Annotated[Settings, Depends(get_settings)],
) -> LanguageModel:
    return OllamaClient(
        settings.ollama_url, settings.ollama_model, settings.llm_context_tokens,
        settings.llm_answer_tokens, settings.llm_timeout_seconds)


ModelDep = Annotated[LanguageModel, Depends(get_language_model)]


def get_llm_service(rag: RagDep, model: ModelDep) -> LLMService:
    return LLMService(rag, model)


LLMDep = Annotated[LLMService, Depends(get_llm_service)]

"""Build, store and open a project's knowledge graph."""

from app.analysis.models import SCHEMA_VERSION
from app.graph.graph_builder import GraphBuilder
from app.graph.graph_queries import GraphQueries
from app.graph.graph_store import load_graph, save_graph
from app.graph.models import Graph
from app.services.analysis_service import AnalysisService


class OutdatedAnalysisError(Exception):
    pass


class GraphService:
    def __init__(self, analysis: AnalysisService) -> None:
        self.analysis = analysis
        self.projects = analysis.projects

    def build(self, project_id: str) -> Graph:
        project = self.projects.get(project_id)
        analysis = self.analysis.load(project_id)
        if analysis.schema_version < SCHEMA_VERSION:
            raise OutdatedAnalysisError(project_id)
        graph = GraphBuilder(project, analysis).build()
        save_graph(graph, self.projects.projects_dir / project.id)
        return graph

    def queries(self, project_id: str) -> GraphQueries:
        project = self.projects.get(project_id)  # validates the id
        return GraphQueries(load_graph(self.projects.projects_dir / project.id))

"""Reports about a stored project: impact, unused code, ML steps, documents
and comparison. They all read the saved analysis and graph."""

import hashlib

from app.advanced.compare import Comparison, Side, compare_projects
from app.advanced.docs import architecture_report
from app.advanced.impact import Impact, analyze_impact
from app.advanced.ml import Pipeline, build_pipeline
from app.advanced.unused import UnusedReport, find_unused
from app.services.graph_service import GraphService
from app.utils.file_filters import decode_text


class InsightService:
    def __init__(self, graphs: GraphService) -> None:
        self.graphs = graphs
        self.analysis = graphs.analysis
        self.projects = graphs.projects

    def impact(self, project_id: str, node_id: str) -> Impact:
        return analyze_impact(self.graphs.queries(project_id), node_id)

    def unused(self, project_id: str) -> UnusedReport:
        queries = self.graphs.queries(project_id)
        analysis = self.analysis.load(project_id)
        sources = {
            path: text for path, data in self.projects.raw_files(project_id)
            if (text := decode_text(data)) is not None
        }
        return find_unused(queries, analysis, sources)

    def ml_pipeline(self, project_id: str) -> Pipeline:
        queries = self.graphs.queries(project_id)
        return build_pipeline(self.analysis.load(project_id), queries)

    def architecture(self, project_id: str) -> str:
        queries = self.graphs.queries(project_id)
        return architecture_report(self.projects.get(project_id), queries)

    def compare(self, base_id: str, other_id: str) -> Comparison:
        return compare_projects(self._side(base_id), self._side(other_id))

    def _side(self, project_id: str) -> Side:
        graph = self.graphs.queries(project_id).data
        # Line endings are ignored: the same file saved on Windows is unchanged.
        hashes = {
            path: hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()
            for path, data in self.projects.raw_files(project_id)
        }
        return Side(id=project_id, name=self.projects.get(project_id).name,
                    hashes=hashes, graph=graph)

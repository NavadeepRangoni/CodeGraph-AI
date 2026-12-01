"""Save graphs as JSON and load them into NetworkX."""

import os
import uuid
from pathlib import Path

import networkx as nx
from pydantic import ValidationError

from app.graph.models import Graph


class GraphNotFoundError(Exception):
    pass


def save_graph(graph: Graph, folder: Path) -> None:
    temporary = folder / f"graph-{uuid.uuid4().hex}.tmp"
    try:
        temporary.write_text(graph.model_dump_json(), encoding="utf-8")
        os.replace(temporary, folder / "graph.json")  # readers never see half a file
    finally:
        temporary.unlink(missing_ok=True)


def load_graph(folder: Path) -> Graph:
    try:
        return Graph.model_validate_json((folder / "graph.json").read_text("utf-8"))
    except (FileNotFoundError, ValidationError) as error:
        raise GraphNotFoundError(folder.name) from error


def to_networkx(graph: Graph) -> nx.MultiDiGraph:
    """A directed graph that allows several relationship types between two nodes."""
    result = nx.MultiDiGraph()
    for node in graph.nodes:
        result.add_node(node.id, data=node)
    for edge in graph.edges:
        result.add_edge(edge.source, edge.target, key=edge.id, data=edge)
    return result

"""The knowledge graph's vocabulary."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel

from app.analysis.models import Confidence


class NodeType(str, Enum):
    PROJECT = "project"
    FOLDER = "folder"
    FILE = "file"
    FUNCTION = "function"
    CLASS = "class"
    API_ENDPOINT = "api_endpoint"
    DATABASE = "database"
    ML_MODEL = "ml_model"
    EXTERNAL = "external"  # a library or name outside the project
    UNRESOLVED = "unresolved"  # a target that could not be established


class EdgeType(str, Enum):
    CONTAINS = "CONTAINS"
    IMPORTS = "IMPORTS"
    DEFINES = "DEFINES"
    CALLS = "CALLS"
    INHERITS = "INHERITS"
    EXPOSES_API = "EXPOSES_API"
    CALLS_API = "CALLS_API"
    CONNECTS_TO_DATABASE = "CONNECTS_TO_DATABASE"
    LOADS_MODEL = "LOADS_MODEL"
    USES_MODEL = "USES_MODEL"
    HANDLES_EVENT = "HANDLES_EVENT"  # a UI element is bound to a function
    RENDERS = "RENDERS"  # a component places another component on screen


class Status(str, Enum):
    VERIFIED = "VERIFIED"  # read directly from the source code
    INFERRED = "INFERRED"  # concluded by matching or heuristics
    UNRESOLVED = "UNRESOLVED"  # cannot be established


class Node(BaseModel):
    id: str
    type: NodeType
    label: str
    path: str | None = None  # file or folder this node belongs to
    line: int | None = None
    end_line: int | None = None
    language: str | None = None
    details: dict[str, str] = {}


class Edge(BaseModel):
    id: str
    source: str
    target: str
    type: EdgeType
    source_file: str | None  # None only for the project's top-level folders
    line: int | None  # None for folder containment, which has no line
    confidence: Confidence
    status: Status
    evidence: str  # why this relationship was recorded
    occurrences: int = 1
    lines: list[int] = []  # further places (first 20)


class Graph(BaseModel):
    project_id: str
    built_at: datetime
    nodes: list[Node]
    edges: list[Edge]
    stats: dict[str, int]
    warnings: list[str]

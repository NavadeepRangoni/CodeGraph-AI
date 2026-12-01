"""Data shapes for questions and grounded answers."""

from typing import Literal

from pydantic import BaseModel, Field

from app.graph.models import EdgeType, Status
from app.rag.models import Mode

Task = Literal["question", "file", "function", "connection"]
# What the automatic check could establish. None of these means "correct".
Grounding = Literal["cited", "uncited", "invalid_citations", "not_generated"]


class Source(BaseModel):
    """A piece of code shown to the model, cited as [S1], [S2] ..."""

    id: str
    path: str
    start_line: int
    end_line: int
    symbol: str | None
    node_id: str
    text: str


class FlowStep(BaseModel):
    """A relationship from static analysis, cited as [R1], [R2] ..."""

    id: str
    from_node: str
    from_label: str
    to_node: str
    to_label: str
    type: EdgeType
    status: Status
    source_file: str | None
    line: int | None
    edge_id: str


class Highlight(BaseModel):
    """What the graph view should emphasise for this answer."""

    node_ids: list[str] = []
    edge_ids: list[str] = []


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    mode: Mode = "hybrid"
    limit: int = Field(default=8, ge=1, le=20)
    preview: bool = False  # gather the evidence without calling the model


class ExplainRequest(BaseModel):
    node_id: str = Field(min_length=1, max_length=600)
    preview: bool = False


class ConnectionRequest(BaseModel):
    source: str = Field(min_length=1, max_length=600)
    target: str = Field(min_length=1, max_length=600)
    preview: bool = False


class Answer(BaseModel):
    task: Task
    question: str
    answer: str | None
    model: str | None = None
    grounding: Grounding = "not_generated"
    cited: list[str] = []
    sources: list[Source] = []
    flow: list[FlowStep] = []
    highlight: Highlight = Highlight()
    warnings: list[str] = []

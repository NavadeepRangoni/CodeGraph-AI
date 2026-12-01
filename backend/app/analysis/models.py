"""The structured facts that analysis extracts. Nothing here is guessed silently:
every heuristic result carries a ``confidence`` and the ``basis`` for it."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel

from app.analysis.text import clean_url, clip

Confidence = Literal["high", "medium", "low"]
# What the first name of a call refers to. None: the file never declares it.
Binding = Literal["definition", "import", "instance", "literal", "unknown", "self"]
# Raised when later phases need facts that older results do not contain.
SCHEMA_VERSION = 2
MAX_LIST = 100
# Every string that originates in uploaded code uses one of these two types.
Text = Annotated[str, AfterValidator(clip)]
# Credentials are removed from the whole value first, then it is shortened.
Url = Annotated[str, AfterValidator(lambda value: clip(clean_url(value)))]
Texts = Annotated[list[Text], AfterValidator(lambda items: items[:MAX_LIST])]


class ImportedName(BaseModel):
    name: Text  # name inside the module ("default" or "*" are possible)
    alias: Text | None = None  # local name, when different


class ImportRef(BaseModel):
    module: Url
    names: Annotated[list[ImportedName], AfterValidator(lambda n: n[:MAX_LIST])] = []
    line: int
    level: int = 0  # Python relative import depth ("from .. import x" is 2)
    reexport: bool = False  # "export ... from" in JavaScript


class ExportRef(BaseModel):
    name: Text
    line: int
    local: Text | None = None  # the name inside this file that is exported


class Symbol(BaseModel):
    kind: Literal["function", "method", "class", "interface", "enum", "type"]
    name: Text
    qualified_name: Text  # e.g. "UserService.find"
    line: int
    end_line: int
    bases: Texts = []  # extends
    implements: Texts = []
    decorators: Texts = []


class CallRef(BaseModel):
    callee: Text  # as written, e.g. "auth.login" or "?.then"
    line: int
    caller: Text | None  # qualified name of the enclosing symbol
    kind: Literal["call", "new", "render"] = "call"
    binding: Binding | None = None
    receiver_type: Text | None = None  # e.g. "UserService" for "users.find"


class UiEvent(BaseModel):
    element: Text  # e.g. "button"
    event: Text  # e.g. "onClick"
    handlers: Texts  # functions referenced or called by the handler
    bindings: list[Binding | None] = []  # one per handler
    receiver_types: list[Text | None] = []
    line: int
    component: Text | None


class ApiRoute(BaseModel):
    method: Text
    path: Text  # includes a prefix declared in the same file
    line: int
    handler: Text | None
    # How "handler" was written: a name to resolve, or an inline callback.
    handler_binding: Binding | Literal["inline"] | None = None
    router: Text | None  # variable or class the route is attached to
    framework: Text
    confidence: Confidence
    basis: Text


class RouterMount(BaseModel):
    parent: Text
    child: Text
    prefix: Text
    line: int


class ApiRequest(BaseModel):
    method: Text  # "UNKNOWN" when it cannot be read from the code
    url: Url | None  # None when the URL is built entirely at runtime
    dynamic: bool  # True when part of the URL is only known at runtime
    line: int
    caller: Text | None
    client: Text
    confidence: Confidence
    basis: Text


class Signal(BaseModel):
    kind: Literal["database", "model_load", "model_train", "model_inference"]
    target: Text  # the function or type that triggered the signal
    resource: Url | None = None  # e.g. a model file name; never a connection string
    origin: Text | None = None  # the call that created the object used
    line: int
    caller: Text | None
    confidence: Confidence
    basis: Text


class FileAnalysis(BaseModel):
    path: str
    language: Text
    status: Literal["ok", "partial", "failed"] = "ok"
    errors: Texts = []
    truncated: bool = False  # True if a list reached its size cap
    imports: list[ImportRef] = []
    exports: list[ExportRef] = []
    symbols: list[Symbol] = []
    calls: list[CallRef] = []
    ui_events: list[UiEvent] = []
    routes: list[ApiRoute] = []
    router_mounts: list[RouterMount] = []
    requests: list[ApiRequest] = []
    signals: list[Signal] = []
    instances: dict[Text, Text] = {}  # variable name -> constructor or declared type


class AnalysisSummary(BaseModel):
    project_id: str
    schema_version: int = 1
    analyzed_at: datetime
    files_analyzed: int
    status_counts: dict[str, int]
    totals: dict[str, int]
    unsupported: dict[str, int]  # language (or "unknown") -> files not analysed
    warnings: list[str]


class ProjectAnalysis(AnalysisSummary):
    files: list[FileAnalysis]

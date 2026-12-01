"""Where a project loads data, trains, evaluates, saves and runs models.

Stages are found from calls in files that import a machine-learning library.
The order of the stages is the usual order of such work. It is not proof that
data flows from one step to the next.
"""

from pydantic import BaseModel

from app.analysis.models import CallRef, FileAnalysis, ProjectAnalysis
from app.graph.graph_queries import GraphQueries
from app.graph.models import EdgeType, Status

STAGES = (
    ("data_loading", "Data loading"),
    ("preprocessing", "Preprocessing"),
    ("model_definition", "Model definition"),
    ("training", "Training"),
    ("evaluation", "Evaluation"),
    ("saving", "Saving"),
    ("loading", "Loading"),
    ("inference", "Inference"),
)
MAX_STEPS = 500
_ML_LIBRARIES = frozenset({
    "sklearn", "torch", "torchvision", "tensorflow", "keras", "xgboost",
    "lightgbm", "catboost", "transformers", "sentence_transformers", "datasets",
    "joblib", "pandas", "numpy", "diffusers", "onnxruntime", "@tensorflow/tfjs",
    "@tensorflow/tfjs-node", "onnxruntime-node", "onnxruntime-web",
})
# Prefixes of full library names, first match wins.
_LIBRARY_CALLS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("evaluation", ("sklearn.metrics.", "sklearn.model_selection.cross_val",
                    "sklearn.model_selection.cross_validate")),
    ("saving", ("joblib.dump", "torch.save", "torch.jit.save",
                "torch.onnx.export", "tensorflow.saved_model.save")),
    ("loading", ("joblib.load", "torch.load", "torch.jit.load", "torch.hub.load",
                 "keras.models.load_model", "tensorflow.keras.models.load_model",
                 "keras.saving.load_model", "tensorflow.saved_model.load",
                 "onnxruntime.InferenceSession", "transformers.pipeline",
                 "sentence_transformers.SentenceTransformer",
                 "sentence_transformers.CrossEncoder")),
    ("data_loading", ("pandas.read_", "numpy.load", "numpy.genfromtxt",
                      "sklearn.datasets.", "datasets.load_dataset",
                      "torch.utils.data.DataLoader", "torchvision.datasets.",
                      "tensorflow.keras.datasets.", "keras.datasets.")),
    ("preprocessing", ("sklearn.preprocessing.", "sklearn.impute.",
                       "sklearn.feature_extraction.", "sklearn.compose.",
                       "sklearn.decomposition.", "sklearn.feature_selection.",
                       "sklearn.model_selection.train_test_split",
                       "pandas.get_dummies", "torchvision.transforms.",
                       "transformers.AutoTokenizer", "pandas.merge")),
    ("model_definition", ("sklearn.ensemble.", "sklearn.linear_model.",
                          "sklearn.svm.", "sklearn.tree.", "sklearn.neighbors.",
                          "sklearn.naive_bayes.", "sklearn.neural_network.",
                          "sklearn.cluster.", "sklearn.pipeline.", "xgboost.XG",
                          "lightgbm.LGBM", "catboost.CatBoost", "torch.nn.Sequential",
                          "keras.Sequential", "keras.models.Sequential",
                          "tensorflow.keras.Sequential",
                          "tensorflow.keras.models.Sequential")),
    ("training", ("xgboost.train", "lightgbm.train", "transformers.Trainer",
                  "torch.optim.")),
)
# Method names that suggest a stage when the library cannot be established.
_METHODS = {
    "fit": "training", "partial_fit": "training", "fit_transform": "preprocessing",
    "transform": "preprocessing", "dropna": "preprocessing",
    "fillna": "preprocessing", "backward": "training",
    "evaluate": "evaluation", "score": "evaluation",
    "save_pretrained": "saving", "from_pretrained": "loading",
    "predict": "inference", "predict_proba": "inference", "generate": "inference",
}
_SIGNAL_STAGES = {
    "model_load": "loading", "model_train": "training",
    "model_inference": "inference",
}


class PipelineStep(BaseModel):
    id: str
    stage: str
    call: str
    path: str
    line: int
    caller: str | None
    node_id: str
    # VERIFIED: the code calls a named library function.
    # INFERRED: the stage was guessed from a method name or an object's origin.
    status: Status
    basis: str


class Stage(BaseModel):
    key: str
    title: str
    steps: list[PipelineStep]


class Link(BaseModel):
    """A call in the graph between two functions that contain pipeline steps."""

    source: str
    target: str
    status: Status


class Pipeline(BaseModel):
    stages: list[Stage]
    links: list[Link]
    libraries: list[str]
    truncated: bool
    notes: list[str]


def build_pipeline(analysis: ProjectAnalysis, queries: GraphQueries) -> Pipeline:
    steps: list[PipelineStep] = []
    libraries: set[str] = set()
    for result in analysis.files:
        names = _imported_names(result)
        used = {library for full in names.values() if (library := _library(full))}
        used |= {library for ref in result.imports
                 if (library := _library(ref.module))}
        if not used:
            continue
        libraries |= used
        steps.extend(_file_steps(result, names, queries))
    steps.sort(key=lambda s: (s.path, s.line, s.stage))
    truncated = len(steps) > MAX_STEPS
    steps = steps[:MAX_STEPS]

    involved = {s.node_id for s in steps}
    links = [
        Link(source=e.source, target=e.target, status=e.status)
        for e in queries.data.edges
        if e.type == EdgeType.CALLS and e.status != Status.UNRESOLVED
        and e.source in involved and e.target in involved and e.source != e.target
    ]
    notes = [
        "Stages are listed in the usual order of machine-learning work. The order "
        "does not prove that one step feeds the next.",
        "VERIFIED means the code calls a named library function. INFERRED means "
        "the stage was guessed from a method name or from where an object came from.",
        "Only calls listed in CodeGraph AI's rules are recognised; custom "
        "wrappers and other libraries may be missed.",
    ]
    if not steps:
        notes.insert(0, "No machine-learning steps were recognised.")
    return Pipeline(
        stages=[Stage(key=key, title=title,
                      steps=[s for s in steps if s.stage == key])
                for key, title in STAGES],
        links=links, libraries=sorted(libraries), truncated=truncated, notes=notes)


def _library(full: str) -> str | None:
    if full.startswith("@"):
        name = "/".join(full.split("/")[:2]).split(".")[0]
    else:
        name = full.split(".")[0]
    return name if name in _ML_LIBRARIES else None


def _imported_names(result: FileAnalysis) -> dict[str, str]:
    """Local name -> full library name, from this file's imports."""
    names: dict[str, str] = {}
    for ref in result.imports:
        if ref.level or ref.module.startswith("."):
            continue  # a file inside the project
        for item in ref.names:
            if item.name == "*":
                if item.alias:
                    names[item.alias] = ref.module
                else:
                    top = ref.module.split(".")[0]
                    names[top] = top
            elif item.name == "default":
                names[item.alias or item.name] = ref.module
            else:
                names[item.alias or item.name] = f"{ref.module}.{item.name}"
    return names


def _qualified(call: CallRef, names: dict[str, str]) -> str | None:
    head, dot, rest = call.callee.partition(".")
    if call.binding != "import" or head not in names:
        return None
    return f"{names[head]}{dot}{rest}"


def _stage_of(full: str) -> str | None:
    for stage, prefixes in _LIBRARY_CALLS:
        if full.startswith(prefixes):
            return stage
    if full.endswith(".from_pretrained") and _library(full):
        return "loading"
    return None


def _file_steps(
    result: FileAnalysis, names: dict[str, str], queries: GraphQueries,
) -> list[PipelineStep]:
    found: dict[tuple[int, str, str], PipelineStep] = {}

    def add(stage: str, call: str, line: int, caller: str | None,
            status: Status, basis: str) -> None:
        key = (line, stage, call)
        if key in found:
            return
        node_id = f"file:{result.path}"
        if caller:
            for kind in ("function", "class"):
                candidate = f"{kind}:{result.path}::{caller}"
                if candidate in queries.graph:
                    node_id = candidate
                    break
        found[key] = PipelineStep(
            id=f"{result.path}:{line}:{stage}:{call}", stage=stage, call=call,
            path=result.path, line=line, caller=caller, node_id=node_id,
            status=status, basis=basis)

    handled: set[tuple[int, str]] = set()
    for call in result.calls:
        full = _qualified(call, names)
        stage = _stage_of(full) if full else None
        if stage:
            add(stage, call.callee, call.line, call.caller, Status.VERIFIED,
                f"calls the library function '{full}'")
            handled.add((call.line, call.callee))
    # Signals add what the rules above could not name. A step already found on
    # the same line for the same stage is the same call.
    for signal in result.signals:
        stage = _SIGNAL_STAGES.get(signal.kind)
        if stage and not any(key[:2] == (signal.line, stage) for key in found):
            verified = signal.confidence == "high" and signal.kind == "model_load"
            add(stage, signal.target, signal.line, signal.caller,
                Status.VERIFIED if verified else Status.INFERRED, signal.basis)
            handled.add((signal.line, signal.target))
    for call in result.calls:
        if (call.line, call.callee) in handled or call.binding in ("definition", "self"):
            continue
        receiver, _, method = call.callee.rpartition(".")
        if not receiver:
            origin = result.instances.get(method, "")
            if origin == "transformers.pipeline":
                add("inference", call.callee, call.line, call.caller, Status.INFERRED,
                    "calls an object created by transformers.pipeline")
            continue
        origin = result.instances.get(receiver, "")
        stage = _METHODS.get(method)
        if method == "save" and _library(origin):
            stage = "saving"
        if stage:
            why = (f"method '{method}' on an object created by '{origin}'" if origin
                   else f"method name '{method}' in a file that imports an ML library")
            add(stage, call.callee, call.line, call.caller, Status.INFERRED, why)
    for symbol in result.symbols:
        if symbol.kind == "class":
            for base in symbol.bases:
                head, dot, rest = base.partition(".")
                full = f"{names.get(head, head)}{dot}{rest}"
                if full in ("torch.nn.Module", "keras.Model", "tensorflow.keras.Model"):
                    add("model_definition", f"class {symbol.name}", symbol.line,
                        symbol.qualified_name, Status.VERIFIED,
                        f"the class extends '{full}'")
    return list(found.values())

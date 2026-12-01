"""Check an answer against the evidence it was given.

These checks catch some kinds of invention (citations and names that do not
exist). They cannot prove that a statement is true.
"""

import re
from dataclasses import dataclass

from app.graph.models import Status
from app.llm.context import Context
from app.llm.models import Grounding

_BRACKET = re.compile(r"\[([^\[\]\n]{1,80})\]")
_CITATION = re.compile(r"[SR]\d{1,4}")
_FILE = re.compile(
    r"(?<![\w./-])[\w./-]{1,150}\.(?:py|jsx?|tsx?|java|json|ya?ml|toml)\b")
_CODE_NAME = re.compile(r"`([A-Za-z_][\w.]{1,80})(?:\([^`\n]{0,80}\))?`")
_MAX_LISTED = 8


@dataclass(frozen=True)
class Check:
    grounding: Grounding
    cited: list[str]
    warnings: list[str]


def _listed(values: list[str]) -> str:
    return ", ".join(values[:_MAX_LISTED]) + (" ..." if len(values) > _MAX_LISTED else "")


def check_answer(answer: str, context: Context, question: str) -> Check:
    known = {s.id for s in context.sources} | {s.id for s in context.flow}
    cited: dict[str, None] = {}
    for group in _BRACKET.findall(answer):
        # Only brackets made of citation ids count, so code like [0] is ignored.
        parts = [p for p in re.split(r"[\s,;]+|\band\b", group) if p]
        if parts and all(_CITATION.fullmatch(p) for p in parts):
            cited.update(dict.fromkeys(parts))
    valid = [c for c in cited if c in known]
    invented = [c for c in cited if c not in known]
    warnings: list[str] = []
    if invented:
        warnings.append(f"The answer cites evidence that does not exist: {_listed(invented)}.")
    if not valid:
        warnings.append("The answer cites no evidence. Treat it as unsupported.")

    evidence = "\n".join(
        [question]
        + [f"{s.path}\n{s.symbol or ''}\n{s.text}" for s in context.sources]
        + [f"{s.from_label} {s.to_label} {s.source_file} {s.type.value}"
           for s in context.flow])
    files = sorted({f for f in _FILE.findall(answer) if f not in evidence})
    if files:
        warnings.append(f"The answer names files absent from the evidence: {_listed(files)}.")
    names = sorted({
        n for n in _CODE_NAME.findall(answer)
        if n not in evidence and not all(part in evidence for part in n.split("."))})
    if names:
        warnings.append(f"The answer names code absent from the evidence: {_listed(names)}.")

    inferred = [s.id for s in context.flow if s.status == Status.INFERRED]
    if inferred:
        warnings.append(
            f"These flow steps are inferred, not proven by the code: {_listed(inferred)}.")
    grounding: Grounding = (
        "invalid_citations" if invented else "cited" if valid else "uncited")
    return Check(grounding, valid, warnings)

"""Cut files into chunks along function and class boundaries."""

from app.analysis.models import FileAnalysis, Symbol
from app.rag.models import Chunk
from app.rag.redaction import CODE_LANGUAGES, redact

_FUNCTIONS = ("function", "method")
_OVERLAP_LINES = 2
_MAX_PIECES_PER_LINE = 20
_MAX_CHUNKS_PER_FILE = 500
# Functions nested deeper than this are covered by their parents' chunks.
_MAX_FUNCTION_NESTING = 2

# (first line, last line, kind, symbol, node id), lines counted from 1
_Span = tuple[int, int, str, str | None, str]


def _windows(lines: list[str], start: int, end: int, limit: int):
    """Yield (first, last, text) pieces of at most ``limit`` characters."""
    first = start
    while first <= end:
        line = lines[first - 1]
        if len(line) > limit:
            for offset in range(0, min(len(line), limit * _MAX_PIECES_PER_LINE), limit):
                yield first, first, line[offset:offset + limit]
            first += 1
            continue
        last, size = first, len(line)
        while last < end and size + 1 + len(lines[last]) <= limit:
            size += 1 + len(lines[last])
            last += 1
        yield first, last, "\n".join(lines[first - 1:last])
        if last >= end:
            return
        # Repeat a little context, but always move forward.
        first = max(first + 1, last + 1 - _OVERLAP_LINES)
        if len(lines[last]) > limit:
            first = last + 1


def _function_spans(path: str, symbols: list[Symbol], lines: list[str]) -> list[_Span]:
    total = len(lines)
    spans: list[_Span] = []
    open_ends: list[int] = []  # ends of the functions around the current one
    ordered = sorted(
        (s for s in symbols if s.kind in _FUNCTIONS), key=lambda s: (s.line, -s.end_line))
    for symbol in ordered:
        first, last = max(1, symbol.line), min(total, symbol.end_line)
        while open_ends and open_ends[-1] < first:
            open_ends.pop()
        if first > last or len(open_ends) >= _MAX_FUNCTION_NESTING:
            continue
        open_ends.append(last)
        # Keep decorators (such as a route path) with their function.
        while first > 1 and symbol.line - first < 20 \
                and lines[first - 2].lstrip().startswith("@"):
            first -= 1
        spans.append((first, last, symbol.kind, symbol.qualified_name,
                      f"function:{path}::{symbol.qualified_name}"))
    return spans


def _spans(path: str, symbols: list[Symbol], lines: list[str]) -> list[_Span]:
    """Functions in full; then each run of lines outside any function."""
    total = len(lines)
    spans = _function_spans(path, symbols, lines)
    # owner[i]: the innermost class around line i + 1, or None.
    owner: list[Symbol | None] = [None] * total
    classes = [s for s in symbols if s.kind not in _FUNCTIONS]
    for symbol in sorted(classes, key=lambda s: (s.line, -s.end_line))[:2000]:
        first, last = max(1, symbol.line), min(total, symbol.end_line)
        if first <= last:
            owner[first - 1:last] = [symbol] * (last - first + 1)
    covered = [False] * total
    reached = 0
    for first, last, *_ in spans:  # sorted by first line
        for index in range(max(first - 1, reached), last):
            covered[index] = True
        reached = max(reached, last)
    index = 0
    while index < total:
        if covered[index]:
            index += 1
            continue
        end = index
        while end + 1 < total and not covered[end + 1] and owner[end + 1] is owner[index]:
            end += 1
        symbol = owner[index]
        if symbol is None:
            spans.append((index + 1, end + 1, "block", None, f"file:{path}"))
        else:
            spans.append((index + 1, end + 1, "class", symbol.qualified_name,
                          f"class:{path}::{symbol.qualified_name}"))
        index = end + 1
    return sorted(spans, key=lambda s: (s[0], s[1]))


def chunk_file(
    path: str, language: str | None, source: str,
    analysis: FileAnalysis | None, max_chars: int,
) -> tuple[list[Chunk], bool]:
    """Return the file's chunks, and whether the per-file limit cut it short."""
    text = redact(source.replace("\r\n", "\n").replace("\r", "\n"), language in CODE_LANGUAGES)
    lines = text.split("\n")
    if analysis and analysis.symbols:
        spans = _spans(path, analysis.symbols, lines)
    else:
        kind = "block" if language in CODE_LANGUAGES else "text"
        spans = [(1, len(lines), kind, None, f"file:{path}")]
    chunks: list[Chunk] = []
    seen: set[tuple[int, int, str]] = set()
    for start, end, kind, symbol, node_id in spans:
        for first, last, piece in _windows(lines, start, end, max_chars):
            # Skip blank pieces, lone brackets and exact repeats.
            if not any(c.isalnum() for c in piece) or (first, last, piece) in seen:
                continue
            if len(chunks) >= _MAX_CHUNKS_PER_FILE:
                return chunks, True
            seen.add((first, last, piece))
            chunks.append(Chunk(
                id=f"{path}#{len(chunks)}", path=path, language=language, kind=kind,
                symbol=symbol, node_id=node_id, start_line=first, end_line=last,
                text=piece))
    return chunks, False


def embedding_text(chunk: Chunk) -> str:
    """The file path and name carry meaning too, so they are embedded as well."""
    heading = f"{chunk.path} {chunk.symbol or ''}".strip()
    return f"{heading}\n{chunk.text}"

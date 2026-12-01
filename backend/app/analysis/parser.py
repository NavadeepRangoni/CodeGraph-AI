"""Choose the analyzer for a file and contain any failure to that file."""

import logging

from app.analysis.java_analyzer import analyze_java
from app.analysis.javascript_analyzer import analyze_javascript
from app.analysis.models import FileAnalysis
from app.analysis.python_analyzer import analyze_python
from app.analysis.typescript_analyzer import analyze_typescript

ANALYZERS = {
    "Python": analyze_python,
    "JavaScript": analyze_javascript,
    "TypeScript": analyze_typescript,
    "Java": analyze_java,
}


def parse_source(path: str, language: str, source: str) -> FileAnalysis:
    # Old Mac line endings would otherwise put everything on line 1.
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    try:
        return ANALYZERS[language](path, source)
    except Exception as error:  # one bad file must never stop the whole project
        logging.getLogger(__name__).exception("Analysis failed for %s", path)
        return failed(path, language, f"Analyzer error: {type(error).__name__}")


def failed(path: str, language: str, reason: str) -> FileAnalysis:
    return FileAnalysis(path=path, language=language, status="failed", errors=[reason])

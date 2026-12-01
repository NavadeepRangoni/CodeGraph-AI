"""Guess a file's language from its name, and recognise configuration files."""

from fnmatch import fnmatchcase
from pathlib import PurePosixPath

# The four languages Phase 3 will analyse.
ANALYSABLE_LANGUAGES = frozenset({"Python", "JavaScript", "TypeScript", "Java"})

_BY_SUFFIX = {
    ".py": "Python", ".pyi": "Python",
    ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".mts": "TypeScript",
    ".cts": "TypeScript",
    ".java": "Java",
    # Recognised and shown in the explorer, but not analysed.
    ".c": "C", ".h": "C", ".cpp": "C++", ".hpp": "C++", ".cs": "C#",
    ".go": "Go", ".rs": "Rust", ".rb": "Ruby", ".php": "PHP",
    ".kt": "Kotlin", ".swift": "Swift", ".sql": "SQL", ".html": "HTML",
    ".css": "CSS", ".scss": "SCSS", ".vue": "Vue", ".svelte": "Svelte",
    ".sh": "Shell", ".ps1": "PowerShell", ".json": "JSON", ".yaml": "YAML",
    ".yml": "YAML", ".toml": "TOML", ".xml": "XML", ".md": "Markdown",
}
_BY_NAME = {"dockerfile": "Dockerfile", "makefile": "Makefile"}

_CONFIG_PATTERNS = (
    "package.json", "tsconfig*.json", "jsconfig.json", "requirements*.txt",
    "pyproject.toml", "setup.py", "setup.cfg", "pipfile", "pom.xml",
    "build.gradle", "build.gradle.kts", "settings.gradle*", "dockerfile",
    "docker-compose*.yml", "docker-compose*.yaml", "compose.yaml", "compose.yml",
    "makefile", "*.config.js", "*.config.ts", "*.config.mjs", "*.config.cjs",
    "application*.properties", "application*.yml", "application*.yaml",
    "angular.json", "manage.py", "pytest.ini", "tox.ini", ".gitignore",
    ".dockerignore", ".env.example", ".env.sample", ".env.template",
)


def detect_language(relative_path: str, first_line: str = "") -> str | None:
    """Return the language name, or None for unsupported files."""
    path = PurePosixPath(relative_path.lower())
    language = _BY_NAME.get(path.name) or _BY_SUFFIX.get(path.suffix)
    if language:
        return language
    if not path.suffix and first_line.startswith("#!"):
        if "python" in first_line:
            return "Python"
        if "node" in first_line:
            return "JavaScript"
        if first_line.rstrip().endswith(("sh", "bash", "zsh")):
            return "Shell"
    return None


def is_config_file(relative_path: str) -> bool:
    name = PurePosixPath(relative_path).name.lower()
    return any(fnmatchcase(name, pattern) for pattern in _CONFIG_PATTERNS)

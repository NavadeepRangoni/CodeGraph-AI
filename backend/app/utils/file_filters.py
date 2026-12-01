"""Rules deciding which files are never stored or indexed."""

import codecs
import re
from fnmatch import fnmatchcase
from pathlib import PurePosixPath

IGNORED_DIRS = frozenset(
    {
        # Requested by the project specification.
        "node_modules", ".git", ".venv", "__pycache__", "dist", "build",
        ".next", "target",
        # Additional caches, tool output and credential folders.
        "venv", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".gradle",
        ".idea", "coverage", "__macosx", ".ssh", ".aws", ".gnupg", ".docker", ".kube",
    }
)

# Matched against the lower-cased file name.
_SECRET_PATTERNS = (
    ".env", ".env.*", ".env_*", ".env-*", "*.env", ".envrc",
    "client_secret*.json", "*.pem.*", "*.key.*", "*.ppk.*",
    "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.ppk",
    "*.kdbx", "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*",
    ".npmrc", ".pypirc", ".netrc", "_netrc", ".htpasswd", ".pgpass",
    ".git-credentials", "shadow", "passwd",
    "credentials", "credentials.*", "secrets", "secrets.*", "secret.*",
    "passwords", "passwords.*", "password.*",
    "service-account*.json", "serviceaccount*.json",
    "*.tfvars", "*.tfstate", "*.tfstate.*",
)
# Templates that document variable names; their content is still scanned.
_ENV_TEMPLATES = frozenset({".env.example", ".env.sample", ".env.template"})
# "secrets.py" or "password.ts" is source code, not a password file.
_SOURCE_SUFFIXES = frozenset({".py", ".js", ".jsx", ".ts", ".tsx", ".java"})

_SECRET_CONTENT = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),  # AWS access key id
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),  # GitHub token
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{60,}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{20,}\b"),  # Slack token
)

_BINARY_SUFFIXES = frozenset(
    """.7z .a .avi .bin .bmp .bz2 .class .db .dll .doc .docx .dylib .ear .eot
    .exe .gif .gz .h5 .ico .jar .jpeg .jpg .joblib .lib .mov .mp3 .mp4 .npy
    .npz .o .obj .onnx .otf .parquet .pdf .pkl .pickle .png .ppt .pptx .pt
    .pth .pyc .pyd .pyo .rar .so .sqlite .sqlite3 .tar .tflite .ttf .war .wav
    .webm .webp .woff .woff2 .xls .xlsx .xz .zip .safetensors .gguf""".split()
)

_GENERATED_NAMES = frozenset(
    {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
     "pipfile.lock", "cargo.lock", "composer.lock", "uv.lock"}
)
_GENERATED_PATTERNS = ("*.min.js", "*.min.css", "*.map", "*.bundle.js", "*_pb2.py")


def ignored_directory(relative_path: str) -> str | None:
    """Return the path of the first ignored parent folder, if there is one."""
    parts = relative_path.split("/")
    for index, part in enumerate(parts[:-1]):
        if part.lower() in IGNORED_DIRS:
            return "/".join(parts[: index + 1])
    return None


def skip_reason_for_name(relative_path: str) -> str | None:
    """Checks that need only the file name, so nothing has to be read."""
    path = PurePosixPath(relative_path.lower())
    name = path.name
    if name not in _ENV_TEMPLATES and path.suffix not in _SOURCE_SUFFIXES:
        if "secrets" in path.parts[:-1] or any(
            fnmatchcase(name, pattern) for pattern in _SECRET_PATTERNS
        ):
            return "secret_file"
    if path.suffix in _BINARY_SUFFIXES:
        return "binary"
    if name in _GENERATED_NAMES or any(
        fnmatchcase(name, pattern) for pattern in _GENERATED_PATTERNS
    ):
        return "generated"
    return None


def decode_text(data: bytes) -> str | None:
    """Decode file bytes, returning None when the content looks binary."""
    # UTF-32 is checked first: its little-endian mark begins like UTF-16's.
    for marks, encoding in (
        ((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE), "utf-32"),
        ((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE), "utf-16"),
    ):
        if data.startswith(marks):
            try:
                text = data.decode(encoding)
            except UnicodeDecodeError:
                return None
            return None if "\x00" in text else text
    if b"\x00" in data:
        return None
    # Legacy encodings are tolerated: undecodable bytes become U+FFFD.
    return data.decode("utf-8-sig", errors="replace")


def skip_reason_for_content(data: bytes) -> str | None:
    """Checks that need the file content."""
    text = decode_text(data)
    if text is None:
        return "binary"
    if any(pattern.search(text) for pattern in _SECRET_CONTENT):
        return "secret_content"
    head = text[:1000]
    if "@generated" in head or "DO NOT EDIT" in head:
        return "generated"
    # Minified code: large files with extremely long average lines.
    if len(text) > 20_000 and len(text) / (text.count("\n") + 1) > 1000:
        return "generated"
    return None

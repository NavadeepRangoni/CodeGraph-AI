"""Validation of untrusted file paths.

A name inside an archive is attacker-controlled text. It must never be joined
to a real directory before it has passed through ``safe_relative_path``.
"""

import re
from pathlib import Path

# Windows treats these as devices, with or without an extension.
_RESERVED = re.compile(r"^(con|prn|aux|nul|conin\$|conout\$|clock\$|com[0-9¹²³]|lpt[0-9¹²³])$", re.IGNORECASE)
_ILLEGAL_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')


class UnsafePathError(ValueError):
    """The path tries to escape the project folder. Reject the whole upload."""


class InvalidNameError(ValueError):
    """The path is harmless but cannot be stored. Skip only this file."""


def safe_relative_path(raw: str, max_length: int, max_depth: int) -> str:
    """Return ``raw`` as a clean relative POSIX path, or raise."""
    text = raw.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise UnsafePathError(f"Absolute path is not allowed: {raw!r}")

    parts = [part for part in text.split("/") if part not in ("", ".")]
    # Windows strips trailing dots and spaces, so ".. " can behave like "..".
    if any(part.rstrip(" .") == "" and part.count(".") >= 2 for part in parts):
        raise UnsafePathError(f"Parent-directory path is not allowed: {raw!r}")
    if not parts:
        raise InvalidNameError("empty_name")

    for part in parts:
        if _ILLEGAL_CHARS.search(part) or part != part.rstrip(" ."):
            raise InvalidNameError("invalid_name")
        if _RESERVED.match(part.split(".")[0].rstrip(" ")):
            raise InvalidNameError("reserved_name")
        try:
            encoded = part.encode("utf-8")
        except UnicodeEncodeError as error:
            raise InvalidNameError("invalid_name") from error
        # File systems limit one name to about 255 units.
        if len(encoded) > 255:
            raise InvalidNameError("path_too_long")

    cleaned = "/".join(parts)
    if len(cleaned) > max_length or len(parts) > max_depth:
        raise InvalidNameError("path_too_long")
    return cleaned


def resolve_inside(root: Path, relative: str) -> Path:
    """Join a validated path to ``root`` and confirm it stayed inside."""
    base = root.resolve()
    target = (base / relative).resolve()
    if not target.is_relative_to(base):
        raise UnsafePathError(f"Path escapes the project folder: {relative!r}")
    return target

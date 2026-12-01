from pathlib import Path

import pytest

from app.utils.security import (
    InvalidNameError,
    UnsafePathError,
    resolve_inside,
    safe_relative_path,
)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("src/app.py", "src/app.py"),
        ("src\\win\\app.py", "src/win/app.py"),
        ("./src//app.py", "src/app.py"),
        ("my folder/héllo.py", "my folder/héllo.py"),
    ],
)
def test_normal_paths_are_cleaned(raw: str, expected: str) -> None:
    assert safe_relative_path(raw, 180, 30) == expected


@pytest.mark.parametrize(
    "raw",
    ["../evil.py", "a/../../evil.py", "a\\..\\evil.py", "/etc/passwd",
     "C:/Windows/x.py", "c:x.py", "\\\\server\\share\\x.py", "a/.. /x.py"],
)
def test_escaping_paths_are_rejected(raw: str) -> None:
    with pytest.raises(UnsafePathError):
        safe_relative_path(raw, 180, 30)


@pytest.mark.parametrize(
    "raw, reason",
    [
        ("", "empty_name"),
        ("CON", "reserved_name"),
        ("src/nul.py", "reserved_name"),
        ("file.py:stream", "invalid_name"),
        ("what?.py", "invalid_name"),
        ("trailing./a.py", "invalid_name"),
        ("a" * 200 + ".py", "path_too_long"),
        ("a/" * 40 + "x.py", "path_too_long"),
    ],
)
def test_unportable_names_are_reported(raw: str, reason: str) -> None:
    with pytest.raises(InvalidNameError, match=reason):
        safe_relative_path(raw, 180, 30)


def test_resolve_inside_blocks_escape(tmp_path: Path) -> None:
    assert resolve_inside(tmp_path, "a/b.py") == tmp_path.resolve() / "a" / "b.py"
    with pytest.raises(UnsafePathError):
        resolve_inside(tmp_path, "../b.py")

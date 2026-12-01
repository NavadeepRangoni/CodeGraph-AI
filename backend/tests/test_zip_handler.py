import io
import stat
import zipfile
from pathlib import Path

import pytest

from app.config import Settings
from app.ingestion.importer import IngestionError, LimitExceededError, ProjectImporter
from app.ingestion.zip_handler import extract_zip
from tests.conftest import build_zip


def run(data: bytes, destination: Path, **limits: int) -> ProjectImporter:
    destination.mkdir(exist_ok=True)
    importer = ProjectImporter(destination, Settings(**limits))
    extract_zip(io.BytesIO(data), importer)
    return importer


def stored(destination: Path) -> set[str]:
    return {p.relative_to(destination).as_posix() for p in destination.rglob("*") if p.is_file()}


def test_nested_files_keep_their_relative_paths(tmp_path: Path) -> None:
    out = tmp_path / "out"
    run(build_zip({"shop/api/main.py": "x=1", "shop/web/App.tsx": "export {}"}), out)

    assert stored(out) == {"shop/api/main.py", "shop/web/App.tsx"}


def test_ignored_and_secret_files_never_reach_disk(tmp_path: Path) -> None:
    out = tmp_path / "out"
    importer = run(
        build_zip({"main.py": "x=1", ".env": "A=1", "node_modules/a/i.js": "1",
                   "node_modules/a/j.js": "2", "logo.png": b"\x89PNG"}),
        out,
    )

    assert stored(out) == {"main.py"}
    assert importer.skipped.by_reason == {
        "secret_file": 1, "ignored_directory": 1, "binary": 1
    }


@pytest.mark.parametrize("name", ["../evil.py", "a/../../evil.py", "/abs.py", "C:\\evil.py"])
def test_path_traversal_rejects_whole_archive(tmp_path: Path, name: str) -> None:
    out = tmp_path / "out"
    with pytest.raises(IngestionError, match="Unsafe archive"):
        run(build_zip({"ok.py": "x=1", name: "bad"}), out)

    assert stored(out) == set()  # nothing written, not even the good file
    assert not (tmp_path / "evil.py").exists()


def test_symbolic_links_are_skipped(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        link = zipfile.ZipInfo("link.py")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, "/etc/passwd")

    importer = run(buffer.getvalue(), tmp_path / "out")

    assert importer.skipped.by_reason == {"symbolic_link": 1}


def test_highly_compressed_file_is_skipped(tmp_path: Path) -> None:
    importer = run(build_zip({"bomb.txt": b"0" * 900_000}), tmp_path / "out")

    assert importer.skipped.by_reason == {"suspicious_compression": 1}


def test_large_file_is_skipped(tmp_path: Path) -> None:
    importer = run(build_zip({"big.py": "x = 1\n" * 50}), tmp_path / "out", max_file_bytes=100)

    assert importer.skipped.by_reason == {"too_large": 1}


def test_total_size_limit(tmp_path: Path) -> None:
    data = build_zip({"a.py": "a" * 60, "b.py": "b" * 60})
    with pytest.raises(LimitExceededError):
        run(data, tmp_path / "out", max_total_bytes=100)


def test_entry_count_limit(tmp_path: Path) -> None:
    data = build_zip({f"f{i}.py": "x" for i in range(5)})
    with pytest.raises(LimitExceededError):
        run(data, tmp_path / "out", max_archive_entries=3)


def test_case_duplicates_and_file_folder_conflicts(tmp_path: Path) -> None:
    importer = run(
        build_zip({"A.py": "1", "a.py": "2", "pkg": "file", "pkg/m.py": "3"}),
        tmp_path / "out",
    )

    assert importer.skipped.by_reason == {"duplicate_path": 1, "path_conflict": 1}


@pytest.mark.parametrize("data", [b"not a zip", build_zip({"a.py": "x" * 500})[:60]])
def test_invalid_archive(tmp_path: Path, data: bytes) -> None:
    with pytest.raises(IngestionError, match="not a valid ZIP"):
        run(data, tmp_path / "out")


def test_corrupt_content_is_rejected(tmp_path: Path) -> None:
    data = bytearray(build_zip({"a.py": "hello world"}, zipfile.ZIP_STORED))
    position = data.index(b"hello")
    data[position] ^= 0xFF  # breaks the checksum

    with pytest.raises(IngestionError, match="not a valid ZIP"):
        run(bytes(data), tmp_path / "out")

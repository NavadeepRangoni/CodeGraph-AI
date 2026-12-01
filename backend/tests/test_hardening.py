"""Regression tests for problems found during the Phase 2 security review."""

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.ingestion.framework_detector import detect_frameworks
from app.ingestion.importer import IngestionError, LimitExceededError, ProjectImporter
from app.ingestion.zip_handler import extract_zip
from app.utils.file_filters import ignored_directory, skip_reason_for_content, skip_reason_for_name
from app.utils.security import InvalidNameError, safe_relative_path
from tests.conftest import build_zip


def run(data: bytes, destination: Path, **limits: int) -> ProjectImporter:
    destination.mkdir(exist_ok=True)
    importer = ProjectImporter(destination, Settings(**limits))
    extract_zip(io.BytesIO(data), importer)
    return importer


@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_unbounded_compression_methods_are_skipped(tmp_path: Path, method: int) -> None:
    importer = run(build_zip({"a.py": "x = 1"}, method), tmp_path / "out")

    assert importer.skipped.by_reason == {"unsupported_compression": 1}


def test_rejected_files_count_toward_read_budget(tmp_path: Path) -> None:
    data = build_zip({f"{i}.py": "# @generated\n" + "x" * 80 for i in range(5)})

    with pytest.raises(LimitExceededError, match="expands"):
        run(data, tmp_path / "out", max_read_bytes=200)


def test_repeated_index_records_are_read_once(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.py", "x = 1")
        archive.filelist.extend([archive.filelist[0]] * 3)

    importer = run(buffer.getvalue(), tmp_path / "out")

    assert importer.accepted_count == 1
    assert importer.skipped.by_reason == {"overlapping_entry": 3}


def test_empty_entry_name_does_not_crash(tmp_path: Path) -> None:
    data = build_zip({"Q.py": "x", "ok.py": "y"}).replace(b"Q.py", b"\x00.py")

    # The local and index names agree, so only the empty name is skipped.
    importer = run(data, tmp_path / "out")

    assert importer.skipped.by_reason == {"empty_name": 1}
    assert importer.accepted_count == 1


def test_damaged_end_record_is_a_client_error(tmp_path: Path) -> None:
    data = bytearray(build_zip({"a.py": "x"}))
    end = data.rindex(b"PK\x05\x06")
    offset = int.from_bytes(data[end + 16 : end + 20], "little")
    data[end + 16 : end + 20] = (offset + 1000).to_bytes(4, "little")

    with pytest.raises(IngestionError):
        run(bytes(data), tmp_path / "out")


def test_zip64_entry_count_is_checked_early(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(zipfile, "ZIP_FILECOUNT_LIMIT", 2)  # forces a ZIP64 record
    data = build_zip({f"{i}.py": "x" for i in range(6)})
    monkeypatch.undo()
    monkeypatch.setattr(zipfile, "ZipFile", None)  # must be rejected before parsing

    with pytest.raises((LimitExceededError, TypeError)) as caught:
        run(data, tmp_path / "out", max_archive_entries=3)
    assert caught.type is LimitExceededError


def test_unwritable_file_is_skipped(tmp_path: Path, monkeypatch) -> None:
    def fail(*args, **kwargs):
        raise OSError(36, "name too long")

    importer = ProjectImporter(tmp_path, Settings())
    monkeypatch.setattr(Path, "mkdir", fail)

    importer.add("a/b.py", 1, lambda: io.BytesIO(b"x"))

    assert importer.skipped.by_reason == {"write_failed": 1}


@pytest.mark.parametrize("name", ["CONIN$", "conout$.py", "é" * 200 + ".py"])
def test_more_unportable_names(name: str) -> None:
    with pytest.raises(InvalidNameError):
        safe_relative_path(name, 400, 30)


@pytest.mark.parametrize(
    "path", ["client_secret_1.json", ".env_local", ".env-prod", "id.ppk.bak", "secrets/db.txt"]
)
def test_more_secret_names(path: str) -> None:
    assert skip_reason_for_name(path) == "secret_file"


def test_more_credential_folders_and_utf32() -> None:
    assert ignored_directory(".docker/config.json")
    assert ignored_directory(".kube/config")
    key = ("k = 'AKIA" + "B" * 16 + "'").encode("utf-32")
    assert skip_reason_for_content(key) == "secret_content"


def test_dependency_lists_are_bounded_and_clean(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        '{"dependencies": {"\\ud800": "1", "react": "1", "aaa": "1", "bbb": "1"}}'
    )
    (tmp_path / "requirements.txt").write_text("flask\n")

    found, dependencies, warnings = detect_frameworks(
        tmp_path, ["package.json", "requirements.txt"], max_manifests=1, max_packages=2
    )

    assert dependencies == {"package.json": ["aaa", "react"]}
    assert [d.name for d in found] == ["React"]
    assert len(warnings) == 2


@pytest.mark.parametrize(
    "charset", ["charset=punycode", "charset=undefined", "charset*=utf-8''punycode",
                'CharSet="idna"', "charset=utf-8; charset=punycode"]
)
def test_only_utf8_requests_are_parsed(api: TestClient, charset: str) -> None:
    response = api.post(
        "/api/projects/folder",
        content=b"--x--\r\n",
        headers={"content-type": f"multipart/form-data; boundary=x; {charset}"},
    )

    assert response.status_code == 415

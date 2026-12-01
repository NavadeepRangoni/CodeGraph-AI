import pytest

from app.utils.file_filters import (
    ignored_directory,
    skip_reason_for_content,
    skip_reason_for_name,
)


@pytest.mark.parametrize(
    "folder",
    ["node_modules", ".git", ".venv", "__pycache__", "dist", "build", ".next", "target"],
)
def test_required_folders_are_ignored(folder: str) -> None:
    assert ignored_directory(f"app/{folder}/x.js") == f"app/{folder}"


def test_a_file_named_like_an_ignored_folder_is_kept() -> None:
    assert ignored_directory("scripts/build") is None


@pytest.mark.parametrize(
    "path",
    [".env", "api/.env.production", "prod.env", "certs/server.pem", "tls.key",
     "id_rsa", "credentials.json", "config/secrets.yaml", "passwords.txt",
     ".npmrc", "terraform.tfstate"],
)
def test_secret_files_are_rejected(path: str) -> None:
    assert skip_reason_for_name(path) == "secret_file"


@pytest.mark.parametrize(
    "path",
    ["auth/password_service.py", "secrets.py", "credentials.ts", ".env.example",
     "monkey.py"],
)
def test_source_files_with_sensitive_words_are_kept(path: str) -> None:
    assert skip_reason_for_name(path) is None


@pytest.mark.parametrize(
    "path, reason",
    [("logo.PNG", "binary"), ("model.pt", "binary"), ("app.min.js", "generated"),
     ("package-lock.json", "generated")],
)
def test_binary_and_generated_names(path: str, reason: str) -> None:
    assert skip_reason_for_name(path) == reason


# Fake secrets are assembled at runtime so this file does not contain them.
@pytest.mark.parametrize(
    "content",
    ["-----BEGIN " + "RSA PRIVATE KEY-----\nabc", "key = 'AKIA" + "A" * 16 + "'",
     "token = 'ghp_" + "a" * 36 + "'"],
)
def test_secrets_inside_source_files_are_detected(content: str) -> None:
    assert skip_reason_for_content(content.encode()) == "secret_content"


def test_content_checks() -> None:
    assert skip_reason_for_content(b"abc\x00def") == "binary"
    assert skip_reason_for_content(b"# @generated\nx = 1") == "generated"
    assert skip_reason_for_content(b"x" * 30_000) == "generated"
    assert skip_reason_for_content("print('hi')".encode("utf-16")) is None
    assert skip_reason_for_content(b"def broken(:\n") is None  # malformed is fine

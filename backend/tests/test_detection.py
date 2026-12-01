from pathlib import Path

import pytest

from app.ingestion.file_scanner import build_tree, scan_files
from app.ingestion.framework_detector import detect_frameworks
from app.ingestion.language_detector import detect_language, is_config_file


@pytest.mark.parametrize(
    "path, language",
    [("a.py", "Python"), ("a.jsx", "JavaScript"), ("a.TSX", "TypeScript"),
     ("A.java", "Java"), ("a.xyz", None), ("Dockerfile", "Dockerfile")],
)
def test_language_by_name(path: str, language: str | None) -> None:
    assert detect_language(path) == language


def test_shebang_and_config() -> None:
    assert detect_language("bin/tool", "#!/usr/bin/env python3") == "Python"
    assert is_config_file("web/package.json")
    assert not is_config_file("web/src/App.tsx")


def write(root: Path, path: str, text: str) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text, encoding="utf-8")


def test_frameworks_come_from_manifests(tmp_path: Path) -> None:
    write(tmp_path, "api/requirements.txt", "fastapi==1.0  # web\n-r other.txt\n")
    write(tmp_path, "web/package.json", '{"dependencies": {"react": "19"}}')
    write(tmp_path, "ml/pyproject.toml", '[project]\ndependencies = ["torch>=2"]\n')
    write(tmp_path, "svc/pom.xml",
          "<project><artifactId>svc</artifactId><!-- <dependency><artifactId>postgresql"
          "</artifactId></dependency> --><dependency><artifactId>"
          "spring-boot-starter-web</artifactId></dependency></project>")
    write(tmp_path, "job/build.gradle",
          "dependencies {\n  implementation 'org.hibernate:hibernate-core:6.0'\n}")

    found, dependencies, warnings = detect_frameworks(
        tmp_path, [e.path for e in scan_files(tmp_path)]
    )

    assert {(d.name, d.evidence_file) for d in found} == {
        ("FastAPI", "api/requirements.txt"),
        ("React", "web/package.json"),
        ("PyTorch", "ml/pyproject.toml"),
        ("Spring Boot Web", "svc/pom.xml"),
        ("Hibernate", "job/build.gradle"),
    }
    assert dependencies["svc/pom.xml"] == ["spring-boot-starter-web"]
    assert warnings == []


@pytest.mark.parametrize(
    "name, text",
    [("package.json", "{broken"), ("pyproject.toml", "= ="),
     ("package.json", "[" * 100_000)], ids=["json", "toml", "deep-json"],
)
def test_malformed_manifest_is_a_warning(tmp_path: Path, name: str, text: str) -> None:
    write(tmp_path, name, text)

    _, _, warnings = detect_frameworks(tmp_path, [name])

    assert warnings == [f"Could not parse {name}"]


@pytest.mark.parametrize("text", ["[]", '{"dependencies": "oops"}', "null"])
def test_oddly_shaped_package_json(tmp_path: Path, text: str) -> None:
    write(tmp_path, "package.json", text)

    assert detect_frameworks(tmp_path, ["package.json"])[0] == []


def test_tree_lists_folders_first(tmp_path: Path) -> None:
    write(tmp_path, "z.py", "a\nb\n")
    write(tmp_path, "pkg/sub/m.py", "x")

    files = scan_files(tmp_path)
    tree = build_tree("demo", files)

    assert [c.name for c in tree.children] == ["pkg", "z.py"]
    assert tree.children[0].children[0].children[0].path == "pkg/sub/m.py"
    assert {f.path: f.lines for f in files}["z.py"] == 2

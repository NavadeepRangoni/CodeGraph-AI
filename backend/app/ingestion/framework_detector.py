"""Detect frameworks from the dependencies a project declares.

Only declarations in manifest files are reported. A declared package is not
proof that the code uses it; Phase 3 checks actual imports.
"""

import json
import re
from pathlib import Path, PurePosixPath

import tomli

from app.models import Detection

# package (lower case) -> (display name, category)
_KNOWN: dict[str, tuple[str, str]] = {
    # Python
    "fastapi": ("FastAPI", "framework"), "flask": ("Flask", "framework"),
    "django": ("Django", "framework"), "streamlit": ("Streamlit", "framework"),
    "sqlalchemy": ("SQLAlchemy", "library"), "pydantic": ("Pydantic", "library"),
    "torch": ("PyTorch", "library"), "tensorflow": ("TensorFlow", "library"),
    "scikit-learn": ("scikit-learn", "library"),
    "transformers": ("Transformers", "library"),
    "pandas": ("pandas", "library"), "pymongo": ("PyMongo", "library"),
    "psycopg2": ("psycopg2", "library"), "psycopg2-binary": ("psycopg2", "library"),
    # JavaScript / TypeScript
    "react": ("React", "framework"), "next": ("Next.js", "framework"),
    "vue": ("Vue", "framework"), "@angular/core": ("Angular", "framework"),
    "svelte": ("Svelte", "framework"), "express": ("Express", "framework"),
    "@nestjs/core": ("NestJS", "framework"), "vite": ("Vite", "library"),
    "axios": ("Axios", "library"), "mongoose": ("Mongoose", "library"),
    "prisma": ("Prisma", "library"), "tailwindcss": ("Tailwind CSS", "library"),
    "typescript": ("TypeScript", "library"),
    # Java (artifact ids)
    "spring-boot-starter": ("Spring Boot", "framework"),
    "spring-boot-starter-web": ("Spring Boot Web", "framework"),
    "spring-boot-starter-data-jpa": ("Spring Data JPA", "library"),
    "hibernate-core": ("Hibernate", "library"),
    "mysql-connector-java": ("MySQL JDBC", "library"),
    "mysql-connector-j": ("MySQL JDBC", "library"),
    "postgresql": ("PostgreSQL JDBC", "library"),
}

_REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
# Anything else (very long or unprintable names) is not a real package.
_PACKAGE_NAME = re.compile(r"[@a-z0-9._/-]{1,214}")
_MANIFEST_NAMES = frozenset(
    {"package.json", "pyproject.toml", "pom.xml", "build.gradle", "build.gradle.kts"}
)


def _requirement_names(lines: list[str]) -> list[str]:
    names = []
    for line in lines:
        match = _REQUIREMENT.match(line)
        if match and "://" not in line:
            names.append(match.group(1).lower().replace("_", "-"))
    return names


def _is_requirements(name: str) -> bool:
    return name.startswith("requirements") and name.endswith(".txt")


def _table(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _parse_manifest(name: str, text: str) -> list[str] | None:
    """Return declared packages, or None if the file is not a manifest."""
    if _is_requirements(name):
        return _requirement_names(text.splitlines())
    if name == "package.json":
        data = _table(json.loads(text))
        return [
            package.lower()
            for section in ("dependencies", "devDependencies", "peerDependencies")
            for package in _table(data.get(section))
        ]
    if name == "pyproject.toml":
        data = tomli.loads(text)
        declared = _table(data.get("project")).get("dependencies")
        names = _requirement_names(
            [item for item in declared if isinstance(item, str)]
            if isinstance(declared, list) else []
        )
        poetry = _table(_table(data.get("tool")).get("poetry"))
        names += [p.lower() for p in _table(poetry.get("dependencies")) if p != "python"]
        return names
    # XML and Gradle are matched as text: no XML parser, so no entity attacks.
    if name == "pom.xml":
        without_comments = "".join(
            part.split("-->", 1)[-1] if index else part
            for index, part in enumerate(text.split("<!--"))
        )
        blocks = without_comments.split("<dependency>")[1:]
        found = (
            re.search(r"<artifactId>\s*([^<\s]+)\s*</artifactId>",
                      block.split("</dependency>")[0])
            for block in blocks
        )
        return [match.group(1).lower() for match in found if match]
    if name in ("build.gradle", "build.gradle.kts"):
        pattern = r"""^[ \t]*(?:implementation|api|runtimeOnly|compileOnly|testImplementation)[ \t(]+["'][^:"'\n]+:([^:"'\n]+)"""
        return [m.lower() for m in re.findall(pattern, text, re.MULTILINE)]
    return None


def detect_frameworks(
    root: Path, paths: list[str], max_manifests: int = 50, max_packages: int = 500
) -> tuple[list[Detection], dict[str, list[str]], list[str]]:
    """Return (detections, dependencies per manifest, warnings)."""
    detections: list[Detection] = []
    dependencies: dict[str, list[str]] = {}
    warnings: list[str] = []
    for path in paths:
        name = PurePosixPath(path).name.lower()
        if name not in _MANIFEST_NAMES and not _is_requirements(name):
            continue
        if len(dependencies) >= max_manifests:
            warnings.append(f"Only the first {max_manifests} manifests were read.")
            break
        try:
            text = (root / path).read_bytes().decode("utf-8-sig", errors="replace")
            packages = _parse_manifest(name, text)
        except (ValueError, RecursionError):
            # Malformed manifests are reported, never fatal.
            warnings.append(f"Could not parse {path}")
            continue
        if packages is None:
            continue
        unique = sorted({p for p in packages if _PACKAGE_NAME.fullmatch(p)})
        if len(unique) > max_packages:
            warnings.append(f"Dependency list of {path} was shortened.")
            # Recognised packages are kept first so detections are not lost.
            unique = sorted(sorted(unique, key=lambda p: p not in _KNOWN)[:max_packages])
        dependencies[path] = unique
        for package in unique:
            if package in _KNOWN:
                display, category = _KNOWN[package]
                detections.append(
                    Detection(name=display, category=category,
                              package=package, evidence_file=path)
                )
    return detections, dependencies, warnings

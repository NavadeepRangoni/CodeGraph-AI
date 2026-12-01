"""Walk a stored project and describe its files and folder hierarchy."""

import os
from pathlib import Path

from app.ingestion.language_detector import detect_language, is_config_file
from app.models import FileEntry, TreeNode
from app.utils.file_filters import IGNORED_DIRS, decode_text


def scan_files(root: Path) -> list[FileEntry]:
    """Recursively list files, never following symbolic links."""
    entries: list[FileEntry] = []
    for folder, subfolders, files in os.walk(root, followlinks=False):
        subfolders[:] = sorted(d for d in subfolders if d.lower() not in IGNORED_DIRS)
        for name in sorted(files):
            full = Path(folder) / name
            if full.is_symlink():
                continue
            data = full.read_bytes()
            text = decode_text(data) or ""
            lines = text.splitlines()
            relative = full.relative_to(root).as_posix()
            entries.append(
                FileEntry(
                    path=relative,
                    size=len(data),
                    language=detect_language(relative, lines[0] if lines else ""),
                    lines=len(lines),
                    is_config=is_config_file(relative),
                )
            )
    return sorted(entries, key=lambda entry: entry.path)


def build_tree(project_name: str, files: list[FileEntry]) -> TreeNode:
    """Turn the flat file list into nested folders (folders listed first)."""
    root = TreeNode(name=project_name, path="", type="folder", children=[])
    folders: dict[str, TreeNode] = {"": root}
    for entry in files:
        parts = entry.path.split("/")
        parent = root
        for depth in range(1, len(parts)):
            key = "/".join(parts[:depth])
            if key not in folders:
                folders[key] = TreeNode(
                    name=parts[depth - 1], path=key, type="folder", children=[]
                )
                parent.children.append(folders[key])
            parent = folders[key]
        parent.children.append(
            TreeNode(name=parts[-1], path=entry.path, type="file",
                     language=entry.language, size=entry.size, children=[])
        )
    for folder in folders.values():
        folder.children.sort(key=lambda n: (n.type == "file", n.name.casefold()))
    return root

"""Download the embedding model once: ``python -m app.rag.download_model``.

This is the only code in the project that downloads a model.
"""

import shutil
import sys

from app.config import get_settings
from app.rag.embedder import (
    MODEL_FILES, MODEL_REPOSITORY, MODEL_REVISION, missing_files, use_local_cache,
)

_NEEDED_BYTES = 300 * 1024 * 1024


def main() -> int:
    folder = get_settings().embedding_model_dir
    if not missing_files(folder):
        print(f"The model is already present in {folder}")
        return 0
    folder.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(folder).free
    if free < _NEEDED_BYTES:
        print(f"Not enough free space: {free // 2**20} MB free, about 300 MB needed.")
        return 1
    use_local_cache(folder.parent)
    from huggingface_hub import snapshot_download

    print(f"Downloading {MODEL_REPOSITORY} (about 92 MB) to {folder}")
    try:
        snapshot_download(
            MODEL_REPOSITORY, revision=MODEL_REVISION, local_dir=folder,
            allow_patterns=list(MODEL_FILES), token=False)
    except Exception as error:  # network and server errors have many types
        print(f"Download failed: {type(error).__name__}: {error}")
        return 1
    if missing := missing_files(folder):
        print(f"Download incomplete. Missing: {', '.join(missing)}")
        return 1
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""The single gate through which every uploaded file reaches the disk.

ZIP uploads and folder uploads both use ``ProjectImporter``, so the security
rules cannot differ between them. Files are only ever written, never run.
"""

import errno
import os
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from app.config import Settings
from app.models import SkippedItem, SkipReport
from app.utils.file_filters import (
    ignored_directory,
    skip_reason_for_content,
    skip_reason_for_name,
)
from app.utils.security import InvalidNameError, resolve_inside, safe_relative_path

MAX_LISTED_SKIPS = 500
# Windows refuses folder paths longer than this unless long paths are enabled.
_WINDOWS_PATH_LIMIT = 247


class IngestionError(Exception):
    """The upload as a whole cannot be accepted."""

    status_code = 400


class LimitExceededError(IngestionError):
    status_code = 413


class StorageFullError(IngestionError):
    status_code = 507


def _path_limit(destination: Path, configured: int) -> int:
    if os.name != "nt":
        return configured
    room = _WINDOWS_PATH_LIMIT - len(str(destination.resolve())) - 1
    return max(0, min(configured, room))


class ProjectImporter:
    def __init__(self, destination: Path, settings: Settings) -> None:
        self.destination = destination
        self.settings = settings
        self.skipped = SkipReport()
        self.accepted_count = 0
        self.accepted_bytes = 0
        self.read_bytes = 0
        self.max_path_length = _path_limit(destination, settings.max_path_length)
        self._seen: set[str] = set()
        self._ignored_dirs: set[str] = set()

    def skip(self, path: str, reason: str) -> None:
        self.skipped.total += 1
        self.skipped.by_reason[reason] = self.skipped.by_reason.get(reason, 0) + 1
        if len(self.skipped.items) < MAX_LISTED_SKIPS:
            # Names can contain unprintable characters; make them JSON-safe.
            safe = path.encode("utf-8", "replace").decode("utf-8")[:300]
            self.skipped.items.append(SkippedItem(path=safe, reason=reason))

    def add(
        self, raw_path: str, declared_size: int, open_stream: Callable[[], BinaryIO]
    ) -> None:
        """Validate one file and store it if every rule allows it.

        ``open_stream`` is called only after the name checks pass, so ignored
        and secret files are never even decompressed.
        """
        try:
            path = safe_relative_path(
                raw_path, self.max_path_length, self.settings.max_path_depth
            )
        except InvalidNameError as error:
            self.skip(raw_path, str(error))
            return

        ignored = ignored_directory(path)
        if ignored:
            # Report the folder once instead of thousands of files inside it.
            if ignored not in self._ignored_dirs:
                self._ignored_dirs.add(ignored)
                self.skip(ignored + "/", "ignored_directory")
            return

        reason = skip_reason_for_name(path)
        if reason is None and declared_size > self.settings.max_file_bytes:
            reason = "too_large"
        if reason:
            self.skip(path, reason)
            return

        # Windows file names are case-insensitive: "A.py" would overwrite "a.py".
        key = path.casefold()
        if key in self._seen:
            self.skip(path, "duplicate_path")
            return

        # Never trust the declared size: read at most one byte past the limit.
        with open_stream() as stream:
            data = stream.read(self.settings.max_file_bytes + 1)
        # Rejected files cost memory and time too, so they share a budget.
        self.read_bytes += len(data)
        if self.read_bytes > self.settings.max_read_bytes:
            raise LimitExceededError("The upload expands to too much data.")
        if len(data) > self.settings.max_file_bytes:
            self.skip(path, "too_large")
            return
        reason = skip_reason_for_content(data)
        if reason:
            self.skip(path, reason)
            return
        if self.accepted_bytes + len(data) > self.settings.max_total_bytes:
            raise LimitExceededError("The project is larger than the total size limit.")

        try:
            target = resolve_inside(self.destination, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            # "x" mode refuses to overwrite an existing file.
            with target.open("xb") as output:
                output.write(data)
        except (FileExistsError, NotADirectoryError, IsADirectoryError):
            self.skip(path, "path_conflict")
            return
        except OSError as error:
            if error.errno == errno.ENOSPC:
                raise StorageFullError("There is no space left to store the project.") from error
            self.skip(path, "write_failed")
            return

        self._seen.add(key)
        self.accepted_count += 1
        self.accepted_bytes += len(data)

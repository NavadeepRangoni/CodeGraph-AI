"""Safe ZIP extraction. ``ZipFile.extractall`` is deliberately not used."""

import shutil
import stat
import tempfile
import zipfile
import zlib
from functools import partial
from typing import BinaryIO

from app.ingestion.importer import IngestionError, LimitExceededError, ProjectImporter
from app.utils.security import InvalidNameError, UnsafePathError, safe_relative_path

# Very small files can compress extremely well without being dangerous.
_RATIO_CHECK_FLOOR = 100 * 1024
# Other methods (BZIP2, LZMA) can expand without a memory limit in Python 3.10.
_SUPPORTED_COMPRESSION = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})


def _check_declared_size(archive: BinaryIO, limit: int) -> None:
    """Reject huge archives before ``zipfile`` loads their whole index."""
    # The private helper is used on purpose: it reads the same end record
    # (including ZIP64) that ``ZipFile`` will trust.
    record = zipfile._EndRecData(archive)
    archive.seek(0)
    if record is None:
        return  # ZipFile will report that this is not a ZIP
    entries = record[zipfile._ECD_ENTRIES_TOTAL]
    index_bytes = record[zipfile._ECD_SIZE]
    # An index record is at least 46 bytes, so its size also bounds the count.
    if entries > limit or index_bytes > limit * 200:
        raise LimitExceededError("The archive contains too many entries.")


def extract_zip(upload: BinaryIO, importer: ProjectImporter) -> None:
    """Feed every acceptable file in the uploaded archive to ``importer``."""
    # Before Python 3.11, the object holding an upload (SpooledTemporaryFile)
    # lacks methods that zipfile needs, so copy it into an ordinary file first.
    with tempfile.TemporaryFile() as archive:
        upload.seek(0)
        shutil.copyfileobj(upload, archive)
        _extract(archive, importer)


def _extract(archive: BinaryIO, importer: ProjectImporter) -> None:
    settings = importer.settings
    try:
        _check_declared_size(archive, settings.max_archive_entries)
        with zipfile.ZipFile(archive) as bundle:
            entries = bundle.infolist()
            if len(entries) > settings.max_archive_entries:
                raise LimitExceededError("The archive contains too many entries.")

            # First pass: refuse a hostile archive before writing anything.
            for info in entries:
                try:
                    safe_relative_path(
                        info.filename, settings.max_path_length, settings.max_path_depth
                    )
                except InvalidNameError:
                    pass  # skipped individually in the second pass

            offsets: set[int] = set()
            for info in entries:
                if not info.filename:
                    importer.skip("", "empty_name")
                    continue
                if info.is_dir():
                    continue
                # Many index records pointing at one blob is a ZIP bomb trick.
                if info.header_offset in offsets:
                    importer.skip(info.filename, "overlapping_entry")
                    continue
                offsets.add(info.header_offset)
                if info.compress_type not in _SUPPORTED_COMPRESSION:
                    importer.skip(info.filename, "unsupported_compression")
                    continue
                if stat.S_ISLNK(info.external_attr >> 16):
                    importer.skip(info.filename, "symbolic_link")
                    continue
                if info.flag_bits & 0x1:
                    importer.skip(info.filename, "encrypted")
                    continue
                if (
                    info.file_size > _RATIO_CHECK_FLOOR
                    and info.file_size
                    > max(info.compress_size, 1) * settings.max_compression_ratio
                ):
                    importer.skip(info.filename, "suspicious_compression")
                    continue
                importer.add(info.filename, info.file_size, partial(bundle.open, info))
    except UnsafePathError as error:
        raise IngestionError(f"Unsafe archive rejected. {error}") from error
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, ValueError) as error:
        raise IngestionError("The file is not a valid ZIP archive.") from error
    except (NotImplementedError, RuntimeError) as error:
        raise IngestionError("The archive uses an unsupported ZIP feature.") from error

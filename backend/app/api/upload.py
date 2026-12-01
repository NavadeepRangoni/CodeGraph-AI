"""Upload endpoints: a ZIP archive, or the files of a locally chosen folder."""

from functools import partial
from pathlib import PurePosixPath
from typing import Annotated

from fastapi import APIRouter, File, Form, Request, UploadFile
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as FormFile

from app.api.dependencies import ServiceDep
from app.ingestion.importer import IngestionError, ProjectImporter
from app.ingestion.zip_handler import extract_zip
from app.models import ProjectDetail
from app.utils.security import UnsafePathError

router = APIRouter(prefix="/projects", tags=["upload"])


# A plain "def" route runs in a worker thread, so extraction does not block.
@router.post("/upload", response_model=ProjectDetail, status_code=201)
def upload_zip(
    service: ServiceDep,
    file: Annotated[UploadFile, File(description="A .zip of your project")],
    name: Annotated[str | None, Form()] = None,
) -> ProjectDetail:
    filename = file.filename or ""
    if not filename.lower().endswith(".zip"):
        raise IngestionError("Only .zip files are accepted.")
    label = name or PurePosixPath(filename.replace("\\", "/")).stem
    return service.create(label, "zip", partial(extract_zip, file.file))


def _load_folder(
    items: list[tuple[str, FormFile]], importer: ProjectImporter
) -> None:
    try:
        for path, upload in items:
            # The importer closes the stream after reading it.
            importer.add(path, upload.size or 0, lambda upload=upload: upload.file)
    except UnsafePathError as error:
        raise IngestionError(f"Unsafe upload rejected. {error}") from error


_FOLDER_SCHEMA = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["files", "paths"],
                    "properties": {
                        "name": {"type": "string"},
                        "files": {"type": "array",
                                  "items": {"type": "string", "format": "binary"}},
                        "paths": {"type": "array", "items": {"type": "string"}},
                    },
                }
            }
        },
    }
}


@router.post(
    "/folder", response_model=ProjectDetail, status_code=201,
    openapi_extra=_FOLDER_SCHEMA,
)
async def upload_folder(request: Request, service: ServiceDep) -> ProjectDetail:
    """Import a folder chosen in the browser.

    The browser sends the file contents plus one relative path per file. The
    server never reads a directory path supplied by a client.
    """
    limit = service.settings.max_archive_entries
    # Parsed by hand because the default limit is only 1000 files.
    async with request.form(max_files=limit, max_fields=limit + 1) as form:
        files = form.getlist("files")
        paths = form.getlist("paths")
        name = form.get("name")
        if (
            not files
            or len(files) != len(paths)
            or not all(isinstance(item, FormFile) for item in files)
            or not all(isinstance(item, str) for item in paths)
        ):
            raise IngestionError("Send matching 'files' and 'paths' fields.")
        label = name if isinstance(name, str) and name else "Local folder"
        load = partial(_load_folder, list(zip(paths, files)))
        return await run_in_threadpool(service.create, label, "folder", load)

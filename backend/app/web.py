"""Serve the built frontend, so one server is enough for everyday use."""

import mimetypes
from pathlib import Path

from fastapi import FastAPI
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

# Only this application's own scripts may run. Inline styles are needed to
# position graph nodes.
_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class _Frontend(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers.update(_HEADERS)
        # The entry page must be rechecked, or an old build would stay in use.
        if response.media_type == "text/html":
            response.headers["Cache-Control"] = "no-cache"
        return response


def serve_frontend(application: FastAPI, folder: Path) -> bool:
    """Serve ``folder`` at "/" if it holds a build. Call after adding API routes."""
    if not (folder / "index.html").is_file():
        return False
    # Some Windows settings label .js files as text, which browsers refuse to run.
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    application.mount("/", _Frontend(directory=folder, html=True), name="frontend")
    return True

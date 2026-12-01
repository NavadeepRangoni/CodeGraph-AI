"""Request guards that run before any route reads the request."""

import re

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import Settings

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_TOO_LARGE = "The upload is larger than the allowed size."
_CHARSET = re.compile(r'charset\*?\s*=\s*"?([^";\s]*)')


def _only_utf8(content_type: str) -> bool:
    lowered = content_type.lower()
    values = _CHARSET.findall(lowered)
    return len(values) == lowered.count("charset") and all(v == "utf-8" for v in values)


class RequestGuardMiddleware:
    """Block cross-site writes, odd text encodings and oversized bodies."""

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope["headers"])
        origin = headers.get(b"origin", b"").decode("latin-1")
        # Any website can make your browser POST a form to 127.0.0.1. Browsers
        # label such requests with an Origin header, which we check. Tools such
        # as curl send no Origin and are unaffected.
        if (
            scope["method"] not in _SAFE_METHODS
            and origin
            and origin not in self.settings.allowed_origins
        ):
            await JSONResponse({"detail": "Origin not allowed."}, 403)(scope, receive, send)
            return

        # Some codecs a client can name are slow enough to freeze the server.
        if not _only_utf8(headers.get(b"content-type", b"").decode("latin-1")):
            await JSONResponse({"detail": "Only UTF-8 is supported."}, 415)(scope, receive, send)
            return

        limit = self.settings.max_upload_bytes
        declared = headers.get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            await JSONResponse({"detail": _TOO_LARGE}, 413)(scope, receive, send)
            return

        received = 0

        async def limited_receive() -> Message:
            # Counts real bytes, covering requests with no Content-Length.
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(413, _TOO_LARGE)
            return message

        await self.app(scope, limited_receive, send)

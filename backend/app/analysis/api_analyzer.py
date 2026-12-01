"""Shared helpers for HTTP routes and requests."""

HTTP_METHODS = frozenset({"get", "post", "put", "delete", "patch", "head", "options"})


def join_paths(*parts: str) -> str:
    """Join route prefixes and paths with exactly one slash between them."""
    joined = "/".join(part.strip("/") for part in parts if part and part.strip("/"))
    result = "/" + joined
    last = parts[-1] if parts else ""
    if joined and last.endswith("/") and last.strip("/"):
        result += "/"
    return result


def looks_like_url(text: str) -> bool:
    return text.startswith(("/", "http://", "https://"))

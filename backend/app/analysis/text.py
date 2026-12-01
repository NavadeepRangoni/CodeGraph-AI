"""Make strings taken from uploaded code safe to store."""

import re

MAX_TEXT = 200
_AUTHORITY = re.compile(r"^((?:[A-Za-z][A-Za-z0-9+.-]*:)?//)(.*)$", re.DOTALL)


def clip(text: str) -> str:
    """Shorten text and replace characters that cannot be saved as JSON."""
    return text[:MAX_TEXT].encode("utf-8", "replace").decode("utf-8")


def clean_url(url: str) -> str:
    """Remove credentials, query strings and fragments so secrets are not kept.

    Call this on the complete string, before any shortening.
    """
    match = _AUTHORITY.match(url)
    if match:
        scheme, rest = match.groups()
        authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
        _, colon, port = authority.partition(":")
        if "@" in authority:
            rest = authority.rsplit("@", 1)[1] + rest[len(authority):]
        elif colon and not (port.isdigit() or port.startswith("{")) and "@" in rest:
            # A password containing "/", "?" or "#".
            rest = rest.rsplit("@", 1)[1]
        url = scheme + rest
    cut = re.search(r"[?#]", url)
    if cut:
        return url[: cut.start()] + cut.group() + "…"
    return url

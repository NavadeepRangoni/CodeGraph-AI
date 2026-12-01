"""Match requests made by one part of a project to routes served by another.

Source code never proves which server receives a request, so every match is an
inference. When two routes fit equally well, none is chosen.
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.analysis.models import ApiRequest, Confidence

_ROUTE_PARAMETER = re.compile(r"^(\{.*\}|:.+|<.*>|\(\?P<.*)$")
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1"})
_RANK = {"high": 2, "medium": 1, "low": 0}
# Upper bound on route comparisons for one project.
MAX_COMPARISONS = 2_000_000


@dataclass(frozen=True)
class Endpoint:
    node_id: str
    method: str
    path: str


@dataclass(frozen=True)
class Match:
    endpoint: Endpoint | None
    confidence: Confidence
    reason: str
    candidates: tuple[str, ...] = ()


def segments(path: str) -> list[str]:
    return [part for part in path.split("/") if part]


def request_segments(url: str) -> tuple[list[str] | None, bool, str]:
    """Return (path segments, unknown prefix, reason it cannot be matched)."""
    url = re.split(r"[?#]…", url)[0]
    prefix = False
    if url.startswith(("http://", "https://", "//")):
        try:
            parts = urlsplit(url)
            host = parts.hostname or ""
        except ValueError:
            return None, False, "the URL could not be read"
        if host not in _LOCAL_HOSTS and "{" not in parts.netloc:
            return None, False, f"the request goes to the external host '{host}'"
        url = parts.path
    found = segments(url)
    # "${API_BASE}/users": the first piece is only known at runtime.
    if url.startswith("{") and found:
        found, prefix = found[1:], True
    if not found and url != "/":
        return None, prefix, "no fixed part of the path is known"
    return found, prefix, ""


def _score(request: list[str], route: list[str]) -> tuple[int, int] | None:
    """(literal matches, -parameters used) when every segment is compatible."""
    literal = parameters = 0
    for asked, served in zip(request, route):
        if _ROUTE_PARAMETER.match(served):
            parameters += 1
        elif asked == served:
            literal += 1
        else:
            return None
    return literal, -parameters


class ApiMatcher:
    def __init__(self, endpoints: list[Endpoint]) -> None:
        self.exact: dict[int, list[tuple[Endpoint, list[str]]]] = defaultdict(list)
        self.by_last: dict[str, list[tuple[Endpoint, list[str]]]] = defaultdict(list)
        for endpoint in endpoints:
            parts = segments(endpoint.path)
            self.exact[len(parts)].append((endpoint, parts))
            if parts:
                last = "*" if _ROUTE_PARAMETER.match(parts[-1]) else parts[-1]
                self.by_last[last].append((endpoint, parts))
        self._cache: dict[tuple[str, str], Match] = {}
        self.comparisons = 0

    def match(self, request: ApiRequest) -> Match:
        if request.url is None:
            return Match(None, "low", "the URL is built entirely at runtime")
        key = (request.method, request.url)
        if key not in self._cache:
            self._cache[key] = self._find(request.method, request.url)
        found = self._cache[key]
        if found.endpoint and _RANK[request.confidence] < _RANK[found.confidence]:
            return Match(found.endpoint, request.confidence, found.reason)
        return found

    def _find(self, method: str, url: str) -> Match:
        asked, prefix, problem = request_segments(url)
        if asked is None:
            return Match(None, "low", problem)

        def allowed(endpoint: Endpoint) -> bool:
            return method == "UNKNOWN" or endpoint.method in (method, "ANY")

        suffix_pool = (self.by_last.get(asked[-1] if asked else "", []),
                       self.by_last.get("*", []))
        self.comparisons += len(self.exact.get(len(asked), []))
        if self.comparisons > MAX_COMPARISONS:
            return Match(None, "low", "the route matching limit was reached")
        options = []
        if not prefix:
            for endpoint, route in self.exact.get(len(asked), []):
                score = _score(asked, route) if allowed(endpoint) else None
                if score is not None:
                    options.append((score, endpoint))
        if options:
            parameters_used = max(score for score, _ in options)[1]
            confidence: Confidence = "high" if parameters_used == 0 else "medium"
            reason = "method and path match"
        else:
            # The request has extra leading segments, e.g. a prefix set elsewhere.
            self.comparisons += sum(len(pool) for pool in suffix_pool)
            if self.comparisons > MAX_COMPARISONS:
                return Match(None, "low", "the route matching limit was reached")
            for endpoint, route in (item for pool in suffix_pool for item in pool):
                if len(route) > len(asked) or (not prefix and len(route) == len(asked)):
                    continue
                score = _score(asked[len(asked) - len(route):], route)
                if allowed(endpoint) and score is not None and score[0] > 0:
                    options.append((score, endpoint))
            confidence = "medium" if prefix else "low"
            reason = "the end of the request path matches the route; the prefix is not proven"
        if not options:
            return Match(None, "low", "no route in the project matches this request")
        best = max(score for score, _ in options)
        winners = [endpoint for score, endpoint in options if score == best]
        if len(winners) > 1:
            return Match(None, "low", "several routes match equally well",
                         tuple(e.node_id for e in winners[:10]))
        if method == "UNKNOWN":
            confidence, reason = "low", reason + "; the request method is unknown"
        return Match(winners[0], confidence, reason)

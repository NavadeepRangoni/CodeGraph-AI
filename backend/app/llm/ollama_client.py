"""Talk to an Ollama server on this computer.

Source code is sent to the model, so only loopback addresses and local models are
accepted, and proxy settings from the environment are ignored.
"""

import json
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_MAX_RESPONSE_BYTES = 4 * 1024 * 1024


class LLMUnavailableError(Exception):
    """Ollama or the model is not ready. The message says what to do."""


class LLMResponseError(Exception):
    """Ollama answered, but not with a usable result."""


@dataclass(frozen=True)
class Completion:
    text: str
    model: str
    cut_off: bool  # the answer reached its length limit
    prompt_tokens: int | None


@dataclass(frozen=True)
class LLMStatus:
    reachable: bool
    model: str
    installed: bool
    models: list[str]
    message: str


def _is_cloud(name: str) -> bool:
    """Ollama "cloud" models run on remote servers."""
    return name.lower().endswith(("-cloud", ":cloud"))


def _full_name(name: str) -> str:
    return name if ":" in name.rsplit("/", 1)[-1] else f"{name}:latest"


class OllamaClient:
    def __init__(
        self, base_url: str, model: str, context_tokens: int, answer_tokens: int,
        timeout_seconds: float, transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.context_tokens = context_tokens
        self.answer_tokens = answer_tokens
        self.timeout = httpx.Timeout(timeout_seconds, connect=5.0)
        self.transport = transport

    def _check_local(self) -> None:
        try:
            parts = urlsplit(self.base_url)
            local = parts.scheme in ("http", "https") and parts.hostname in _LOCAL_HOSTS
        except ValueError:
            local = False
        if not local:
            raise LLMUnavailableError(
                "The Ollama address must point to this computer, "
                "for example http://127.0.0.1:11434.")
        if _is_cloud(self.model):
            raise LLMUnavailableError(
                f"'{self.model}' is a cloud model, which would send your code to a "
                "remote server. Choose a local model.")

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        self._check_local()
        try:
            with httpx.Client(
                base_url=self.base_url, timeout=self.timeout, trust_env=False,
                transport=self.transport,
            ) as client, client.stream(method, path, json=body) as response:
                data = bytearray()
                for piece in response.iter_bytes():
                    data.extend(piece)
                    if len(data) > _MAX_RESPONSE_BYTES:
                        raise LLMResponseError("Ollama sent an unexpectedly large reply.")
                status = response.status_code
        except httpx.ConnectError as error:
            raise LLMUnavailableError(
                f"Ollama is not running at {self.base_url}. Start the Ollama app.") from error
        except httpx.TimeoutException as error:
            raise LLMResponseError(
                "The model took too long. Try a smaller model or a shorter question.") from error
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise LLMResponseError(f"Could not talk to Ollama: {error}") from error
        try:
            result = json.loads(bytes(data))
        except (ValueError, RecursionError):
            result = None
        if status == 404 and path == "/api/chat":
            raise LLMUnavailableError(
                f"The model '{self.model}' is not installed. Run: ollama pull {self.model}")
        if status != 200:
            detail = result.get("error") if isinstance(result, dict) else None
            raise LLMResponseError(
                f"Ollama returned error {status}: {str(detail or 'no details')[:300]}")
        if not isinstance(result, dict):
            raise LLMResponseError("Ollama sent a reply that could not be read.")
        return result

    def status(self) -> LLMStatus:
        try:
            listed = self._request("GET", "/api/tags").get("models")
        except (LLMUnavailableError, LLMResponseError) as error:
            return LLMStatus(False, self.model, False, [], str(error))
        entries = listed if isinstance(listed, list) else []
        names = sorted(
            str(e["name"]) for e in entries
            if isinstance(e, dict) and e.get("name") and not e.get("remote_host"))
        installed = _full_name(self.model) in {_full_name(n) for n in names}
        message = "Ready." if installed else (
            f"The model is not installed. Run: ollama pull {self.model}")
        return LLMStatus(True, self.model, installed, names, message)

    def chat(self, system: str, user: str) -> Completion:
        result = self._request("POST", "/api/chat", {
            "model": self.model,
            "stream": False,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            # A low temperature keeps the model close to the given evidence.
            "options": {"temperature": 0.1, "num_ctx": self.context_tokens,
                        "num_predict": self.answer_tokens},
        })
        message = result.get("message")
        text = message.get("content") if isinstance(message, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise LLMResponseError("The model returned an empty answer.")
        count = result.get("prompt_eval_count")
        return Completion(
            text=text.strip(), model=self.model,
            cut_off=result.get("done_reason") == "length",
            prompt_tokens=count if isinstance(count, int) else None)

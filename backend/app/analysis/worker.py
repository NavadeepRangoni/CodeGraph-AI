"""Run parsers in a separate process.

On Python 3.10 a small, deeply nested file can crash the interpreter inside
``ast.parse``. A crash cannot be caught with ``try``; in a child process it
only ends the child, and a new one is started for the next file.
"""

import multiprocessing
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess
from types import TracebackType

from app.analysis.models import FileAnalysis
from app.analysis.parser import failed, parse_source

_START_TIMEOUT = 60.0
_READY = "ready"


def _serve(connection: Connection) -> None:
    connection.send(_READY)
    while True:
        try:
            job = connection.recv()
        except EOFError:
            return
        if job is None:
            return
        connection.send(parse_source(*job).model_dump())


class IsolatedParser:
    """Context manager owning one reusable parser process."""

    def __init__(self, timeout: float = 20.0) -> None:
        self.timeout = timeout
        self._context = multiprocessing.get_context("spawn")  # same on Windows
        self._process: BaseProcess | None = None
        self._connection: Connection | None = None

    def __enter__(self) -> "IsolatedParser":
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self._stop()

    def _start(self) -> Connection:
        if self._connection is not None:
            return self._connection
        ours, theirs = self._context.Pipe()
        process = self._context.Process(target=_serve, args=(theirs,), daemon=True)
        process.start()
        theirs.close()
        self._process, self._connection = process, ours
        try:
            if not ours.poll(_START_TIMEOUT) or ours.recv() != _READY:
                raise RuntimeError("The parser process did not start.")
        except (EOFError, OSError) as error:
            self._stop()
            raise RuntimeError("The parser process did not start.") from error
        except RuntimeError:
            self._stop()
            raise
        return ours

    def _stop(self) -> None:
        if self._connection is not None:
            self._connection.close()
        if self._process is not None:
            self._process.join(1)
            if self._process.is_alive():
                self._process.kill()
                self._process.join()
        self._process = self._connection = None

    def parse(self, path: str, language: str, source: str) -> FileAnalysis:
        connection = self._start()
        try:
            connection.send((path, language, source))
            if not connection.poll(self.timeout):
                self._stop()
                return failed(path, language, "Parsing took too long and was stopped.")
            return FileAnalysis.model_validate(connection.recv())
        except (EOFError, OSError):
            self._stop()
            return failed(path, language, "The parser crashed on this file.")

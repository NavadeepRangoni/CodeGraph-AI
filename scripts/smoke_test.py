"""Run the whole workflow against a running backend and write a report.

    python scripts/smoke_test.py                   the bundled sample projects
    python scripts/smoke_test.py --zip my.zip      one of your own projects

PASS and FAIL are checks with one right answer. NOTE records model behaviour,
which a person has to judge.
"""

import argparse
import io
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
QUESTION = "Explain what happens when I click the Login button"
LOGIN = "function:demo_shop/frontend/src/LoginForm.tsx::LoginForm"
DATABASE = "database:sqlite3.connect"
EXPECTED_PATH = [
    ("HANDLES_EVENT", "VERIFIED"), ("CALLS", "VERIFIED"), ("CALLS_API", "INFERRED"),
    ("EXPOSES_API", "VERIFIED"), ("CALLS", "VERIFIED"), ("CALLS", "VERIFIED"),
    ("CONNECTS_TO_DATABASE", "VERIFIED"),
]


class Stop(Exception):
    """A step failed that the later steps depend on."""


class Run:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        self.lines: list[str] = []
        self.failures = 0

    def say(self, line: str) -> None:
        self.lines.append(line)
        print(line, flush=True)

    def check(self, passed: bool, text: str) -> bool:
        self.failures += not passed
        self.say(f"{'PASS' if passed else 'FAIL'}  {text}")
        return passed

    def call(self, label: str, method: str, url: str, **options):
        """One request that must succeed. Returns its JSON."""
        started = time.monotonic()
        response = self.client.request(method, url, **options)
        took = time.monotonic() - started
        if not response.is_success:
            self.check(False, f"{label}: HTTP {response.status_code} {response.text[:300]}")
            raise Stop
        self.check(True, f"{label} ({took:.1f}s)")
        return response.json() if response.content else None


def sample_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in ("demo_shop", "demo_java"):
            for path in sorted((ROOT / "sample_projects" / name).rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(ROOT / "sample_projects").as_posix())
    return buffer.getvalue()


def workflow(run: Run, archive: bytes, name: str, sample: bool, keep: bool) -> None:
    status = run.call("system status", "GET", "/api/system/status")
    for item in status["checks"]:
        run.say(f"NOTE  {item['name']}: {item['detail']}")
    ready = {item["name"]: item["ready"] for item in status["checks"]}

    project = run.call(
        "upload", "POST", "/api/projects/upload", files={"file": (name, archive)})
    base = f"/api/projects/{project['id']}"
    try:
        run.say(f"NOTE  {project['file_count']} files, languages {project['languages']}")
        analysis = run.call("analyse", "POST", f"{base}/analyze")
        graph = run.call("build graph", "POST", f"{base}/graph/build")
        run.say(f"NOTE  analysis: {analysis}")
        run.say(f"NOTE  graph: {graph['stats']}")
        if sample:
            path = run.call("path query", "GET", f"{base}/graph/path",
                            params={"source": LOGIN, "target": DATABASE})
            steps = [(s["edge"]["type"], s["edge"]["status"]) for s in path["steps"]]
            run.check(steps == EXPECTED_PATH,
                      "login path has the seven expected steps, with the request inferred")

        if not ready["Embedding model"]:
            run.check(False, "search and questions skipped: no embedding model")
            return
        index = run.call("build search index", "POST", f"{base}/index")
        run.say(f"NOTE  {index['chunk_count']} chunks")
        for mode, query in (("semantic", "where are user credentials checked"),
                            ("graph", QUESTION), ("hybrid", QUESTION)):
            found = run.call(f"{mode} search", "POST", f"{base}/search",
                             json={"query": query, "mode": mode, "limit": 5})
            run.say(f"NOTE  {mode} results for '{query}':")
            for hit in found["hits"]:
                chunk = hit["chunk"]
                run.say(f"        {chunk['path']}:{chunk['start_line']} {chunk['symbol'] or ''}")

        question = QUESTION if sample else "What are the main parts of this project?"
        preview = run.call("gather evidence", "POST", f"{base}/ask",
                           json={"question": question, "preview": True})
        if sample:
            shown = {(s["type"], s["status"]) for s in preview["flow"]}
            run.check(set(EXPECTED_PATH) <= shown and bool(preview["sources"]),
                      "evidence for the question covers the whole login flow")
        if not ready["Language model"]:
            run.say("NOTE  model answer skipped: the language model is not ready")
            return
        answer = run.call("model answer", "POST", f"{base}/ask", json={"question": question})
        run.say(f"NOTE  model {answer['model']}, grounding: {answer['grounding']}")
        for step in answer["flow"]:
            run.say(f"        [{step['id']}] {step['status']} {step['from_label']} "
                    f"{'HANDLED_BY' if step['type'] == 'EXPOSES_API' else step['type']} "
                    f"{step['to_label']}")
        run.say("NOTE  answer:\n" + answer["answer"])
        for warning in answer["warnings"]:
            run.say(f"NOTE  warning: {warning}")
    finally:
        if keep:
            run.say(f"NOTE  project kept: {project['id']}")
        else:
            run.call("delete project", "DELETE", base)


def run_all(
    client: httpx.Client, archive: bytes, name: str, sample: bool, keep: bool
) -> Run:
    run = Run(client)
    try:
        workflow(run, archive, name, sample, keep)
    except Stop:
        pass
    except httpx.HTTPError as error:
        run.check(False, f"could not talk to the backend: {type(error).__name__}: {error}")
    run.say(f"RESULT {'all checks passed' if not run.failures else f'{run.failures} failed'}")
    return run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--zip", type=Path, help="test your own project")
    parser.add_argument("--keep", action="store_true", help="do not delete the project")
    options = parser.parse_args()
    if options.zip and not options.zip.is_file():
        print(f"No such file: {options.zip}")
        return 2
    archive = options.zip.read_bytes() if options.zip else sample_zip()
    name = options.zip.name if options.zip else "samples.zip"
    # Loading a model and answering on a CPU can take many minutes.
    with httpx.Client(base_url=options.url, timeout=1200, trust_env=False) as client:
        run = run_all(client, archive, name, options.zip is None, options.keep)
    folder = ROOT / "storage" / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    report = folder / f"smoke-{datetime.now():%Y%m%d-%H%M%S}.txt"
    report.write_text("\n".join(run.lines) + "\n", encoding="utf-8")
    print(f"Report written to {report}")
    return 1 if run.failures else 0


if __name__ == "__main__":
    # Model answers may contain characters a Windows console cannot show.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    sys.exit(main())

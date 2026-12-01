from fastapi.testclient import TestClient

from app.advanced.docs import code, text
from tests.test_analysis_api import demo_files, upload
from tests.test_graph_api import DATABASE, FORM, prepared


def ids(items: list[dict]) -> list[str]:
    return [i["node"]["id"].split("::")[-1].split("@")[0] for i in items]


def test_impact_walks_back_from_database_to_the_button(api: TestClient) -> None:
    base = prepared(api, demo_files())

    result = api.get(f"{base}/impact", params={"node": DATABASE}).json()

    status = dict(zip(ids(result["affected"]),
                      (a["status"] for a in result["affected"])))
    assert status["find_user"] == "VERIFIED"
    assert status["authenticate"] == "VERIFIED"
    assert status["api:POST /api/login"] == "VERIFIED"
    # Beyond the HTTP match, nothing may be called verified.
    assert status["LoginForm"] == "INFERRED"
    assert status["LoginForm.handleLogin"] == "INFERRED"
    assert FORM in {a["node"]["id"] for a in result["affected"]}
    assert result["endpoints"]
    assert any(f["path"].endswith("api.ts") and f["status"] == "INFERRED"
               for f in result["files"])


def test_impact_of_files_classes_and_bad_nodes(api: TestClient) -> None:
    base = prepared(api, {
        "pkg/base.py": "class Base:\n    def run(self):\n        return 1\n",
        "pkg/use.py": ("from pkg.base import Base\n\nclass Child(Base):\n    pass\n\n"
                       "def go():\n    Base().run()\n"),
        "pkg/far.py": "from pkg.use import go\n\ndef top():\n    go()\n",
    })

    whole = api.get(f"{base}/impact", params={"node": "file:pkg/base.py"}).json()
    assert {f["path"] for f in whole["files"]} == {"pkg/use.py", "pkg/far.py"}
    assert "function:pkg/base.py::Base.run" in whole["members"]

    one = api.get(f"{base}/impact",
                  params={"node": "class:pkg/base.py::Base"}).json()
    assert {"Child", "go", "top"} <= set(ids(one["affected"]))
    assert one["importing_files"] == ["pkg/use.py"]
    assert not any(i.startswith("class:pkg/base.py") or "Base.run" in i
                   for i in (a["node"]["id"] for a in one["affected"]))

    leaf = api.get(f"{base}/impact",
                   params={"node": "function:pkg/far.py::top"}).json()
    assert leaf["affected"] == []
    assert any("does not prove" in n for n in leaf["notes"])
    assert api.get(f"{base}/impact", params={"node": "nope"}).status_code == 404
    assert api.get(f"{base}/impact",
                   params={"node": "folder:pkg"}).status_code == 422


def test_unused_candidates_are_cautious(api: TestClient) -> None:
    base = prepared(api, {
        "shop/main.py": ("from shop.util import used, imported_only\n\n"
                         "def main():\n    used()\n"),
        "shop/util.py": (
            "def used():\n    return 1\n\n"
            "def imported_only():\n    return 2\n\n"
            "def forgotten():\n    return forgotten()\n\n"
            "@register\ndef decorated():\n    pass\n\n"
            "class Box:\n    def __init__(self):\n        pass\n"
            "    def peek(self):\n        pass\n"),
        "shop/orphan.py": "VALUE = 1\n",
        "tests/test_util.py": "def test_nothing():\n    pass\n",
    })

    report = api.get(f"{base}/unused").json()

    found = {c["name"]: c for c in report["symbols"]}
    assert set(found) == {"imported_only", "forgotten", "Box", "Box.peek"}
    assert found["forgotten"]["verdict"] == "no_mention"
    assert found["forgotten"]["confidence"] == "medium"
    assert found["imported_only"]["verdict"] == "mentioned"
    assert found["imported_only"]["confidence"] == "low"
    assert found["Box.peek"]["confidence"] == "low"
    assert [f["path"] for f in report["files"]] == ["shop/orphan.py"]
    assert report["skipped"]["test code"] == 1
    assert "not proof" in report["notes"][0]


def test_sample_project_does_not_report_its_login_flow(api: TestClient) -> None:
    base = prepared(api, demo_files())

    found = {c["name"]: c
             for c in api.get(f"{base}/unused").json()["symbols"]}

    assert not set(found) & {"authenticate", "find_user", "login",
                             "LoginForm.handleLogin"}
    # Used only as a type annotation, so it can be no more than a weak candidate.
    assert found["LoginRequest"]["verdict"] == "mentioned"
    assert found["LoginRequest"]["confidence"] == "low"


TRAIN = """import joblib
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score
from sklearn.model_selection import train_test_split


def load():
    return pd.read_csv("data.csv")


def train():
    frame = load().dropna()
    a, b, c, d = train_test_split(frame, frame)
    model = RandomForestClassifier()
    model.fit(a, c)
    accuracy_score(d, model.predict(b))
    joblib.dump(model, "model.pkl")
"""
SERVE = """import joblib


def answer(row):
    model = joblib.load("model.pkl")
    return model.predict(row)
"""


def test_ml_pipeline_stages_and_status(api: TestClient) -> None:
    base = prepared(api, {"ml/train.py": TRAIN, "ml/serve.py": SERVE,
                          "ml/plain.py": "def fit(x):\n    layout.fit()\n"})

    pipeline = api.get(f"{base}/ml-pipeline").json()

    stages = {s["key"]: {(x["call"], x["status"]) for x in s["steps"]}
              for s in pipeline["stages"]}
    assert ("pd.read_csv", "VERIFIED") in stages["data_loading"]
    assert ("train_test_split", "VERIFIED") in stages["preprocessing"]
    assert ("RandomForestClassifier", "VERIFIED") in stages["model_definition"]
    assert ("model.fit", "INFERRED") in stages["training"]
    assert ("accuracy_score", "VERIFIED") in stages["evaluation"]
    assert ("joblib.dump", "VERIFIED") in stages["saving"]
    assert ("joblib.load", "VERIFIED") in stages["loading"]
    assert ("model.predict", "INFERRED") in stages["inference"]
    assert [x["call"] for s in pipeline["stages"] if s["key"] == "loading"
            for x in s["steps"]] == ["joblib.load"]
    assert not any(x["path"] == "ml/plain.py"
                   for s in pipeline["stages"] for x in s["steps"])
    assert any(link["target"].endswith("::load") for link in pipeline["links"])
    assert pipeline["libraries"] == ["joblib", "pandas", "sklearn"]


def test_an_aliased_loader_is_listed_once(api: TestClient) -> None:
    base = prepared(api, {"a.py": (
        "from sentence_transformers import SentenceTransformer\n\n"
        "def load():\n    return SentenceTransformer('m')\n")})

    pipeline = api.get(f"{base}/ml-pipeline").json()

    steps = [x for s in pipeline["stages"] for x in s["steps"]]
    assert [(x["stage"], x["call"]) for x in steps] == [
        ("loading", "SentenceTransformer")]


def test_project_without_ml_says_so(api: TestClient) -> None:
    base = prepared(api, {"a.py": "x = 1\n"})

    pipeline = api.get(f"{base}/ml-pipeline").json()

    assert all(not s["steps"] for s in pipeline["stages"])
    assert "No machine-learning steps" in pipeline["notes"][0]


def test_architecture_report(api: TestClient) -> None:
    base = prepared(api, demo_files())

    response = api.get(f"{base}/architecture")

    assert response.headers["content-type"].startswith("text/markdown")
    report = response.text
    for heading in ("## Overview", "## Folder dependencies", "## API endpoints",
                    "## Databases and models", "## Request flows",
                    "## Limits of this report"):
        assert heading in report
    assert "`POST /api/login`" in report
    assert "sqlite3.connect" in report
    assert "```mermaid" in report and "-.->" in report
    assert "HANDLED BY" not in report or "(VERIFIED)" in report


def test_report_escapes_untrusted_names() -> None:
    assert code("a`b|c\nd") == "`a'b\\|c d`"
    assert text("<img src=x> [l](y)") == "\\<img src=x\\> \\[l\\](y)"


def test_compare_two_versions(api: TestClient) -> None:
    first = {
        "app-v1/main.py": ("from fastapi import FastAPI\nfrom helper import greet\n"
                           "app = FastAPI()\n\n@app.get('/hello')\ndef hello():\n"
                           "    return greet()\n"),
        "app-v1/helper.py": "def greet():\n    return 'hi'\n",
        "app-v1/old.py": "def old():\n    pass\n",
    }
    second = {
        "app-v2/main.py": ("# moved down a line\n"
                           + first["app-v1/main.py"].replace("'/hello'", "'/hello'")
                           + "\n@app.get('/bye')\ndef bye():\n    return 'bye'\n"),
        "app-v2/helper.py": first["app-v1/helper.py"].replace("\n", "\r\n"),
        "app-v2/new.py": "def new():\n    pass\n",
    }
    base = prepared(api, first)
    other = prepared(api, second).rsplit("/", 1)[1]

    result = api.get(f"{base}/compare", params={"other": other}).json()

    assert result["stripped"] == {"base": "app-v1/", "other": "app-v2/"}
    assert result["files"]["added"] == ["new.py"]
    assert result["files"]["removed"] == ["old.py"]
    assert result["changed_files"] == ["main.py"]
    assert result["unchanged_count"] == 1
    assert result["endpoints"]["added"] == ["api:GET /bye"]
    assert result["endpoints"]["removed"] == []
    assert "function:new.py::new" in result["symbols"]["added"]
    assert "function:old.py::old" in result["symbols"]["removed"]
    assert not any(d["target"] == "function:helper.py::greet"
                   for d in result["dependencies_removed"])


def test_compare_with_itself_and_missing_projects(api: TestClient) -> None:
    base = prepared(api, demo_files())
    own = base.rsplit("/", 1)[1]

    same = api.get(f"{base}/compare", params={"other": own}).json()

    assert same["changed_count"] == 0
    assert same["dependencies_added_count"] == same["dependencies_removed_count"] == 0
    missing = api.get(f"{base}/compare", params={"other": "0" * 32})
    assert missing.status_code == 404
    assert api.get(f"{base}/compare",
                   params={"other": "../../etc"}).status_code == 404
    bare = upload(api, {"a.py": "x = 1\n"})
    assert api.get(f"{base}/compare", params={"other": bare}).status_code == 404


def test_reports_need_a_graph(api: TestClient) -> None:
    base = f"/api/projects/{upload(api, {'a.py': 'x = 1'})}"

    for path in ("unused", "ml-pipeline", "architecture"):
        assert api.get(f"{base}/{path}").status_code == 404

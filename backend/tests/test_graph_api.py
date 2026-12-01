from fastapi.testclient import TestClient

from tests.test_analysis_api import demo_files, upload

FORM = "function:demo_shop/frontend/src/LoginForm.tsx::LoginForm"
DATABASE = "database:sqlite3.connect"


def prepared(api: TestClient, files: dict[str, str]) -> str:
    base = f"/api/projects/{upload(api, files)}"
    assert api.post(f"{base}/analyze").status_code == 200
    assert api.post(f"{base}/graph/build").status_code == 200
    return base


def test_login_button_to_database(api: TestClient) -> None:
    base = prepared(api, demo_files())

    strict = api.get(f"{base}/graph/path", params={"source": FORM, "target": DATABASE})
    assert strict.json()["found"] is True
    assert strict.json()["status"] == "INFERRED"  # the HTTP hop is a match, not proof
    assert [(s["edge"]["type"], s["to_node"].split("::")[-1].split("@")[0])
            for s in strict.json()["steps"]] == [
        ("HANDLES_EVENT", "LoginForm.handleLogin"), ("CALLS", "login"),
        ("CALLS_API", "api:POST /api/login"), ("EXPOSES_API", "login"),
        ("CALLS", "authenticate"), ("CALLS", "find_user"),
        ("CONNECTS_TO_DATABASE", DATABASE),
    ]

    flow = api.get(f"{base}/graph/flow", params={"start": FORM}).json()
    assert DATABASE in {n["id"] for n in flow["nodes"]}
    assert flow["steps"][0]["depth"] == 1
    shallow = api.get(f"{base}/graph/flow", params={"start": FORM, "depth": 1}).json()
    assert DATABASE not in {n["id"] for n in shallow["nodes"]}


def test_node_search_filters_and_views(api: TestClient) -> None:
    base = prepared(api, demo_files())

    found = api.get(f"{base}/graph/search", params={"q": "authenticate"}).json()
    detail = api.get(f"{base}/graph/node", params={"id": found[0]["id"]}).json()
    assert [e["type"] for e in detail["incoming"]].count("CALLS") == 1
    assert detail["outgoing"][0]["source_file"].endswith("auth_service.py")

    calls = api.get(f"{base}/graph", params={"edge_type": "CALLS"}).json()
    assert {e["type"] for e in calls["edges"]} == {"CALLS"}
    inferred = api.get(f"{base}/graph", params={"status": "INFERRED"}).json()
    assert {e["status"] for e in inferred["edges"]} == {"INFERRED"}
    files = api.get(f"{base}/graph", params={"level": "file"}).json()
    assert not {n["type"] for n in files["nodes"]} & {"function", "class", "api_endpoint"}
    assert any(e["type"] == "CALLS" and e["target"].endswith("auth_service.py")
               for e in files["edges"])


def test_circular_dependencies(api: TestClient) -> None:
    base = prepared(api, {
        "a.py": "import b\n", "b.py": "import c\n", "c.py": "import a\n",
        "d.py": "import a\n",
    })

    cycles = api.get(f"{base}/graph/cycles").json()

    assert [c["files"] for c in cycles] == [["a.py", "b.py", "c.py"]]
    assert cycles[0]["status"] == "VERIFIED"
    assert len(cycles[0]["example"]) == 3


def test_errors_and_staleness(api: TestClient) -> None:
    base = f"/api/projects/{upload(api, {'a.py': 'x = 1'})}"
    assert api.post(f"{base}/graph/build").status_code == 404  # not analysed yet
    assert api.get(f"{base}/graph").status_code == 404
    api.post(f"{base}/analyze")
    api.post(f"{base}/graph/build")
    assert api.get(f"{base}/graph").status_code == 200
    assert api.get(f"{base}/graph/node", params={"id": "nope"}).status_code == 404
    api.post(f"{base}/analyze")  # new results make the old graph invalid
    assert api.get(f"{base}/graph").status_code == 404


def test_old_analysis_must_be_rerun(api: TestClient, settings) -> None:
    project = upload(api, {"a.py": "x = 1"})
    base = f"/api/projects/{project}"
    api.post(f"{base}/analyze")
    stored = settings.storage_dir / "projects" / project / "analysis.json"
    stored.write_text(stored.read_text().replace('"schema_version":2', '"schema_version":1'))

    assert api.post(f"{base}/graph/build").status_code == 409

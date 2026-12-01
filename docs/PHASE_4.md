# Phase 4: Knowledge graph

## 1. Objective

Join the separate facts from Phase 3 into one directed graph, so you can ask:
which files depend on each other, where are the import cycles, and what can happen
after a click, down to the database or model call.

## 2. How it works

A **graph** is a set of **nodes** (things) and **edges** (relationships with a
direction). Code is a network, not a list, so questions such as "what is reachable
from this button?" become walks along edges.

**NetworkX** is a Python library that holds the graph in memory and supplies tested
algorithms (here: cycle detection). It needs no database server, which suits a local
tool. The graph is saved as `graph.json` and loaded into NetworkX for queries.

Nodes: `project`, `folder`, `file`, `function`, `class`, `api_endpoint`, `database`,
`ml_model`, plus two additions:

| Added node | Why |
|---|---|
| `external` | A library or outside code, for example `os` or `axios` |
| `unresolved` | Something referred to that could not be identified. Keeping it visible is better than dropping it or guessing |

Edges: your ten types, plus two additions needed to trace a UI click:

| Added edge | Meaning |
|---|---|
| `HANDLES_EVENT` | A component attaches a function to `onClick`, `onSubmit` and similar |
| `RENDERS` | A component displays another component |

Every edge stores `source`, `target`, `type`, `source_file`, `line`, `confidence`,
`status` and `evidence` (a sentence saying why the edge exists).

### Status

| Status | Meaning here | Example |
|---|---|---|
| `VERIFIED` | Established from the source by static rules | `from database import find_user`, then `find_user()` |
| `INFERRED` | Likely, but depends on an assumption | `repository.findById()` where only the declared type is known |
| `UNRESOLVED` | The target cannot be established | A name imported from two different places |

Two rules are worth knowing:

- **A browser request matched to a server route is never better than `INFERRED`.**
  Source code cannot prove which server receives a request. If two routes fit
  equally well, neither is chosen.
- No language model is used yet. `INFERRED` currently comes from static rules only.

`VERIFIED` means "the code says so", not "this ran". Unusual runtime behaviour, such
as replacing a function while the program runs, can still make it wrong.

### Construction, in order

1. Nodes for the project, folders and files (`CONTAINS`).
2. Nodes for classes and functions (`DEFINES`).
3. `IMPORTS`: turn each import into a project file or an external library.
4. `INHERITS`, `CALLS`, `HANDLES_EVENT`, `RENDERS`: find what each name refers to.
5. Routes, including router prefixes set in other files (`EXPOSES_API`).
6. Match requests to routes (`CALLS_API`).
7. Database and ML edges.

Step 4 is the hard part. `resolver.py` looks at what a name means in its own scope,
follows imports and re-exports to the defining file, and looks through base classes
for methods. It stops and answers `UNRESOLVED` when there are several candidates.

### Traversal

| Query | Method |
|---|---|
| Flow | Breadth-first search: all one-step moves, then all two-step moves, and so on. A visited set stops loops |
| Path | The same search using only `VERIFIED` edges first, then allowing `INFERRED` |
| Cycles | Strongly connected components: groups of files that can all reach each other through imports |

An endpoint has an incoming `EXPOSES_API` edge from its handler function. A flow
walks that one edge backwards (marked `reversed: true`) to get from a request to
the code that serves it.

## 3. Data flow and new structure

```
POST /api/projects/{id}/graph/build
  api/graph.py -> services/graph_service.py
      reads analysis.json
      graph/graph_builder.py  -> graph/resolver.py, graph/api_matcher.py
      graph/graph_store.py    -> storage/projects/<id>/graph.json
GET .../graph/...             -> graph/graph_queries.py (NetworkX)
```

```
backend/app/graph/
  models.py  resolver.py  api_matcher.py  graph_builder.py  graph_store.py  graph_queries.py
backend/app/api/graph.py
backend/app/services/graph_service.py
backend/tests/test_graph_builder.py  test_graph_api.py  test_graph_accuracy.py
```

| Addition to your structure | Reason |
|---|---|
| `models.py` | One definition of node, edge and status shared by all graph code |
| `resolver.py` | Name lookup is large and is where wrong edges would come from, so it is separate and testable |
| `api_matcher.py` | Matching URLs to routes is a different problem with its own uncertainty rules |

Phase 3 analyzers changed too: they now record what each call name was bound to, so
the resolver does not have to guess. **Old analysis results must be re-run.**

## 4. Install and test

Stop the backend. This overwrites these files; back up any you edited:

```
README.md
backend\requirements.txt
backend\app\config.py
backend\app\main.py
backend\app\api\dependencies.py
backend\app\services\analysis_service.py
backend\app\analysis\models.py
backend\app\analysis\import_analyzer.py
backend\app\analysis\python_analyzer.py
backend\app\analysis\javascript_analyzer.py
backend\app\analysis\java_analyzer.py
backend\tests\test_health.py
```

```powershell
Expand-Archive "$env:USERPROFILE\Downloads\CodeGraph-AI-phase4-update.zip" -DestinationPath D:\ -Force

$cache = "D:\CodeGraph-AI\.cache"
$env:PIP_CACHE_DIR="$cache\pip"; $env:TEMP="$cache\tmp"; $env:TMP="$cache\tmp"

Set-Location D:\CodeGraph-AI\backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

New package: `networkx` (small; no model or data downloads). Expected: `215 passed`.

## 5. Try it (second PowerShell window)

```powershell
$work = "D:\CodeGraph-AI\.cache\tmp\p4"
New-Item -ItemType Directory -Force $work | Out-Null
Compress-Archive D:\CodeGraph-AI\sample_projects\demo_shop, D:\CodeGraph-AI\sample_projects\demo_java "$work\samples.zip" -Force

$project = curl.exe -s -F "file=@$work\samples.zip" http://127.0.0.1:8000/api/projects/upload | ConvertFrom-Json
$base = "http://127.0.0.1:8000/api/projects/$($project.id)"

Invoke-RestMethod -Method Post "$base/analyze" | Out-Null
Invoke-RestMethod -Method Post "$base/graph/build" | ConvertTo-Json -Depth 4
```

Your Login question, as a path from the component to the database:

```powershell
$from = [uri]::EscapeDataString("function:demo_shop/frontend/src/LoginForm.tsx::LoginForm")
$to   = [uri]::EscapeDataString("database:sqlite3.connect")
$path = Invoke-RestMethod "$base/graph/path?source=$from&target=$to"
$path.status
$path.steps | ForEach-Object {
  [pscustomobject]@{ type=$_.edge.type; status=$_.edge.status; line=$_.edge.line; to=$_.to_node }
} | Format-Table -AutoSize -Wrap
```

Expected: overall `INFERRED`, in this order:

| Edge | Status | Reaches |
|---|---|---|
| `HANDLES_EVENT` | VERIFIED | `handleLogin` |
| `CALLS` | VERIFIED | `login` in `api.ts` |
| `CALLS_API` | **INFERRED** | `POST /api/login` |
| `EXPOSES_API` (reversed) | VERIFIED | `login` in `main.py` |
| `CALLS` | VERIFIED | `authenticate` |
| `CALLS` | VERIFIED | `find_user` |
| `CONNECTS_TO_DATABASE` | VERIFIED | `sqlite3.connect` |

The single weak link is the browser-to-server step, so the whole path is `INFERRED`.

```powershell
Invoke-RestMethod "$base/graph/flow?start=$from&depth=10" | ConvertTo-Json -Depth 6
Invoke-RestMethod "$base/graph/search?q=login" | Format-Table type, label, path, line
Invoke-RestMethod "$base/graph?level=file" | ConvertTo-Json -Depth 5
Invoke-RestMethod "$base/graph/cycles"
```

The samples have no import cycle, so the last command returns nothing. To see one,
create two files, `a.py` containing `import b` and `b.py` containing `import a`, zip
them, then upload, analyze, build and call `graph/cycles`.

## 6. API

All paths start with `/api/projects/{id}`. Interactive documentation:
<http://127.0.0.1:8000/docs>.

| Method and path | Purpose |
|---|---|
| `POST /graph/build` | Build and save; returns counts and warnings |
| `GET /graph?level=full\|file&edge_type=&status=` | Graph JSON, optionally filtered |
| `GET /graph/node?id=` | One node, its edges and neighbours |
| `GET /graph/search?q=&type=&limit=` | Find nodes by name or path |
| `GET /graph/flow?start=&depth=&include_unresolved=` | Everything reachable from a node |
| `GET /graph/path?source=&target=&include_unresolved=` | Strongest path between two nodes |
| `GET /graph/cycles` | Circular file imports |

404: project, analysis, graph or node not found. 409: analysis is from an older
version; run `analyze` again.

## 7. Important code explained

- **`graph_builder.edge`**: repeated relationships are merged into one edge with an
  occurrence count and line list. Different statuses are never merged.
- **`resolver.Target`**: every lookup answers with a target *and* its status, so
  doubt is carried into the edge.
- **`resolver._cached`**: each lookup is computed once, with a project-wide limit, so
  tangled re-exports cannot stall the build.
- **Route completeness**: a route on a router with no visible mount is `INFERRED`,
  because a prefix may be added somewhere the analysis cannot see.
- **`graph_store.save_graph`**: writes a temporary file, then renames it, so an
  interrupted build cannot leave half a graph.

## 8. Limitations

- Static analysis only. A missing edge does not prove there is no relationship.
- A flow lists possible paths in the code, not execution order or conditions.
- Dynamic calls, reflection, dependency injection and mounts made in loops are
  often unresolved. Injected TypeScript types are not followed.
- Some forms are conservatively unresolved, for example `exports.f = function () {}`.
- Express `app.use` or NestJS global prefixes that are set indirectly may be missing
  from a route path.
- A database node names the library or technology seen in code, not a running server.
- `evidence` is an explanation, not a copy of the source line.
- Imports used only for type checking are counted in cycles.
- The edge-accuracy review was my own: the separate reviewer stopped at a usage
  limit before reporting. Check important edges against your code.
- Tested on Linux only.

## 9. Debugging

| Symptom | Fix |
|---|---|
| `No module named networkx` | Rerun the requirements install with the venv's Python |
| 409 on `graph/build` | Run `analyze` again |
| `No graph found` | Run `graph/build` first |
| `Node not found` | Get the exact id from `graph/search`, and escape it with `[uri]::EscapeDataString` |
| An edge looks wrong | Send me its `source_file`, `line`, `evidence` and the code around that line |

## 10. Completion checklist

- [ ] `215 passed`
- [ ] The sample path has the seven steps and statuses in section 5
- [ ] Your two-file cycle is reported
- [ ] A graph of one of your own projects has edges that match its code

Reply "Phase 4 complete" or paste the error before Phase 5 (RAG).

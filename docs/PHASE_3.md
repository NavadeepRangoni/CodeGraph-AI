# Phase 3: Code analysis

## 1. Objective

Read every Python, JavaScript, TypeScript and Java file in a stored project and extract
facts with line numbers: imports, exports, functions, classes, methods, calls,
inheritance, UI events, API routes, API requests, database connections and ML model
operations. Output is structured JSON. Linking facts across files is Phase 4.

## 2. How parsing works

A **syntax tree** represents code by structure. `auth.check(user)` becomes a *call*
node whose function is an *attribute* (`auth` . `check`) with one argument. Walking the
tree finds real calls and ignores the same text in a comment or string.

| Parser | Used for | Behaviour on broken code |
|---|---|---|
| Python `ast` | Python | Stops at the first syntax error: status `failed` |
| Tree-sitter | JavaScript, TypeScript, Java | Recovers and continues: status `partial` |

Analysis takes two passes over each file:

1. **Context:** what does each name mean, in each scope? Imports, constructed objects
   (`app = FastAPI()`), parameters and local variables.
2. **Extraction:** record symbols and calls, and classify them using that context.

This is why `load()` imported from `joblib` is reported as model loading, while a
parameter or local function called `load` is not.

## 3. Verified facts and heuristics

Symbols, imports and calls are read directly from the tree. Routes, requests,
database and ML results are *classifications*, so each has `confidence` and `basis`:

| Confidence | Meaning | Example |
|---|---|---|
| high | The file proves it | `app` is created from `fastapi.FastAPI` |
| medium | Strong supporting evidence | `model.predict()` where `model = joblib.load(...)` |
| low | Naming and shape only | `apiClient.delete("/d")`, client defined elsewhere |

These are not yet the graph's VERIFIED / INFERRED / UNRESOLVED labels. Phase 4
assigns those when it tries to connect facts.

## 4. Data flow and new structure

```
POST /api/projects/{id}/analyze
  api/analysis.py -> services/analysis_service.py
      -> analysis/worker.py     separate process, per-file timeout
          -> analysis/parser.py  picks the analyzer
              python_analyzer / javascript_analyzer / typescript_analyzer / java_analyzer
  -> storage/projects/<id>/analysis.json
```

```
backend/app/analysis/
  models.py  collector.py  text.py  import_analyzer.py  api_analyzer.py
  signal_analyzer.py  treesitter_utils.py  parser.py  worker.py
  python_analyzer.py  javascript_analyzer.py  typescript_analyzer.py  java_analyzer.py
```

Changes to your proposed structure:

| Change | Reason |
|---|---|
| No `function_analyzer.py` | Function extraction depends on each language's tree, so it lives in each analyzer |
| `signal_analyzer.py` | Database and ML detection shared by languages |
| `worker.py` | Crash and hang isolation (below) |
| `models.py`, `collector.py`, `text.py`, `treesitter_utils.py` | Shared shapes, limits, safe strings |

### Why a separate process

On Python 3.10.0 a small, deeply nested file makes `ast.parse` crash the interpreter
(reproduced on Linux). `try/except` cannot catch that. In a child process only the
child dies: that file is marked `failed`, a new child starts and analysis continues.

## 5. Install and test

Stop the backend. This overwrites `README.md`, `backend\requirements.txt`,
`backend\app\config.py`, `backend\app\main.py`, `backend\app\api\dependencies.py` and
`backend\tests\test_health.py`; back up any you edited.

```powershell
Expand-Archive "$env:USERPROFILE\Downloads\CodeGraph-AI-phase3-update.zip" -DestinationPath D:\ -Force

$cache = "D:\CodeGraph-AI\.cache"
$env:PIP_CACHE_DIR="$cache\pip"; $env:TEMP="$cache\tmp"; $env:TMP="$cache\tmp"

Set-Location D:\CodeGraph-AI\backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

New packages: `tree-sitter` and its JavaScript, TypeScript and Java grammars
(prebuilt Windows packages exist, so no compiler is needed).

Expected: `184 passed`.

## 6. Try it (second window)

```powershell
$work = "D:\CodeGraph-AI\.cache\tmp\p3"
New-Item -ItemType Directory -Force $work | Out-Null
Compress-Archive D:\CodeGraph-AI\sample_projects\demo_shop, D:\CodeGraph-AI\sample_projects\demo_java "$work\samples.zip" -Force

$project = curl.exe -s -F "file=@$work\samples.zip" http://127.0.0.1:8000/api/projects/upload | ConvertFrom-Json
$base = "http://127.0.0.1:8000/api/projects/$($project.id)"

Invoke-RestMethod -Method Post "$base/analyze" | ConvertTo-Json -Depth 5
$analysis = Invoke-RestMethod "$base/analysis"
$analysis.files.routes   | Format-Table method, path, handler, line, confidence
$analysis.files.requests | Format-Table method, url, caller, line, confidence
$analysis.files.signals  | Format-Table kind, target, caller, line
Invoke-RestMethod "$base/analysis/file?path=demo_shop/frontend/src/LoginForm.tsx" | ConvertTo-Json -Depth 6
```

Expected: 7 files analyzed, all `ok`.

| Fact | File and line |
|---|---|
| `button` `onClick` -> `handleLogin` | `LoginForm.tsx` 18 |
| `handleLogin` calls `login` | `LoginForm.tsx` 10 |
| `POST /api/login` request | `api.ts` 2 |
| `POST /api/login` route, handler `login` | `backend/main.py` 16 |
| `login` calls `authenticate` | `backend/main.py` 18 |
| database `sqlite3.connect` | `database.py` 5 |
| `GET /api/users/{id}` route | `UserController.java` 17 |
| database (Spring Data repository) | `UserRepository.java` 5 |

Those first six rows are the pieces of your Login example. Phase 4 joins them.

Output shape (one route):

```json
{"method": "POST", "path": "/api/login", "line": 16, "handler": "login",
 "router": "app", "framework": "FastAPI", "confidence": "high",
 "basis": "'app' is created from fastapi.FastAPI"}
```

## 7. API

| Method and path | Purpose |
|---|---|
| `POST /api/projects/{id}/analyze` | Analyse, save, return counts |
| `GET /api/projects/{id}/analysis` | All results |
| `GET /api/projects/{id}/analysis/file?path=...` | One file |

404 means the project or analysis does not exist.

## 8. Important code explained

- **`import_analyzer.Scope`**: each function, class or block records its names. Lookup
  walks outwards. A name given two meanings in one scope becomes *unknown*.
- **Tree walks use a list as a stack**, not recursion, so deep nesting cannot overflow.
- **`models.py`**: every stored string is shortened and made JSON-safe centrally; URLs
  and import paths have credentials, query strings and fragments removed first.
- **`signal_analyzer`**: requires import evidence. `layout.fit()` is ignored.
- **Limits** (`config.py`): 20 s per file, 300 s and 40 MB of source per project,
  150,000 facts per project, 3,000 items per list in a file. Skips appear in
  `warnings`; capped lists set `truncated`.

## 9. What static analysis misses here

An absent result does not prove absence.

- Dynamic behaviour: `getattr`, reflection, computed route paths, dependency injection.
- Methods on objects whose origin is not visible (for example a model passed in as a
  parameter). This favours fewer false matches over completeness.
- Router prefixes set in another file (recorded as `router_mounts`; Phase 4 resolves
  them where possible). Mounts made through loop variables stay unresolved.
- Flask, FastAPI, Django, Express, Fastify, NestJS and Spring patterns are covered
  partially; JAX-RS and others are not. Java ML calls are not detected.
- Python is parsed with 3.10 grammar: newer syntax is reported as a failed file.
- Passwords written directly into code can still be present in the stored source.
- The parser process has a time limit but no memory limit.
- Tested on Linux only.

## 10. Debugging

| Symptom | Fix |
|---|---|
| `No module named tree_sitter` | Rerun the requirements install with the venv's Python |
| `The parser process did not start` | Run uvicorn from `backend`; send me the console output |
| One file says `crashed` or `too long` | Expected containment; send me the file if it is normal code |
| `syntax error` on valid TypeScript | Send me the line; the grammar may not support that syntax |
| `No analysis found` | Run the `analyze` request first |

## 11. Completion checklist

- [ ] `184 passed`
- [ ] Sample analysis reports 7 files, all `ok`
- [ ] The facts in the section 6 table appear with those lines
- [ ] Analysing one of your own projects gives results that match its code

Reply "Phase 3 complete" or paste the error before Phase 4 (knowledge graph).

# Phase 1: Environment and project setup

## 1. Objective

Get a FastAPI backend and a React frontend running on your machine and prove they
can talk to each other. No analysis, RAG, ChromaDB, embeddings, Ollama or graphs yet.

## 2. Architecture overview

The finished system (Phase 1 builds only the parts marked *):

```
Browser: React UI *  (explorer, graph, chat, details)
   |  HTTP + JSON through Axios *
FastAPI backend *
   |
   +-- Ingestion      ZIP/folder -> safe file list                  (Phase 2)
   +-- Analysis       files -> syntax trees -> facts + line numbers (Phase 3)
   +-- Graph          facts -> typed nodes and edges (NetworkX)     (Phase 4)
   +-- RAG            chunks -> embeddings -> ChromaDB              (Phase 5)
   +-- LLM            retrieved evidence -> Ollama -> answer        (Phase 6)
```

How data will flow later:

1. **Parsing** turns source text into a syntax tree, so "this is a function call on
   line 42" is read from structure, not guessed from text.
2. **The knowledge graph** stores those facts as nodes (files, functions) and edges
   (CALLS, IMPORTS). **Traversal** means following edges from a node to find what it
   depends on, or what depends on it.
3. **Embeddings** turn a code chunk into a list of numbers so that text with similar
   meaning lands close together. ChromaDB finds the closest chunks to a question.
4. **Hybrid retrieval** uses that search to find starting points, then walks the graph
   to pull in connected code that does not sound like the question.
5. **The LLM** receives only a prompt: your question plus the retrieved code with file
   paths and line numbers.

Each of these is explained in depth in the phase that builds it.

## 3. Why each Phase 1 technology

| Tool | Why |
|---|---|
| FastAPI | Typed Python web API with automatic validation and interactive docs |
| Uvicorn | The server process that runs the FastAPI app |
| Pydantic / pydantic-settings | Validates response data and configuration |
| React + TypeScript | Component-based UI; type errors are caught before running |
| Vite | Fast development server and production build |
| Tailwind CSS | Styling with utility classes, no separate stylesheet per component |
| Axios | HTTP client with timeouts and structured errors |
| Pytest, Vitest, Testing Library | Backend and frontend tests |

React Flow is part of the stack but is not installed until it is needed.

## 4. Folder structure

```
CodeGraph-AI/
  backend/
    app/
      main.py            creates the FastAPI app
      config.py          settings
      api/health.py      GET /api/health
    tests/test_health.py
    requirements.txt
    pytest.ini
  frontend/
    src/
      main.tsx           starts React
      App.tsx            top-level component
      pages/Home.tsx
      components/BackendStatus.tsx (+ .test.tsx)
      services/api.ts    all HTTP calls
      types/health.ts    shape of the backend response
      test/setup.ts
    index.html, package.json, package-lock.json
    vite.config.ts, vitest.config.ts, tsconfig.json
  docs/  sample_projects/  storage/
  README.md  .gitignore
```

Differences from your proposed structure, and why:

- **Added `api/health.py`**: keeps routes out of `main.py`, following the pattern the
  other routers will use.
- **Later modules are not created yet**: empty placeholder files would be unfinished
  code. Each phase adds its own.
- **`__init__.py` files** mark folders as Python packages.

## 5. Prerequisites

Open PowerShell and check:

```powershell
py -3.10 --version     # expected: Python 3.10.0
node --version         # needed: 22.22.2+ (22.x), 24.15.0+ (24.x), or 26+
npm.cmd --version
Get-PSDrive C, D       # shows free space
```

If `py` is not found, try `python --version`. If Node is missing or older, install an
LTS release from https://nodejs.org and choose a D: folder (for example
`D:\Tools\nodejs`) in the installer.

Disk use measured on Linux (Windows will be similar): `node_modules` about 125 MB,
virtual environment about 35 MB, plus download caches. No models are downloaded.

## 6. Create D:\CodeGraph-AI

Download `CodeGraph-AI-phase1.zip`. Adjust the first line if it is not in Downloads.

```powershell
$zip = "$env:USERPROFILE\Downloads\CodeGraph-AI-phase1.zip"
Test-Path D:\CodeGraph-AI      # should print False; if True, stop and check that folder
Expand-Archive -Path $zip -DestinationPath D:\
Set-Location D:\CodeGraph-AI
Get-ChildItem
```

Expected: `backend`, `docs`, `frontend`, `sample_projects`, `storage`, `.gitignore`,
`README.md`.

## 7. Keep caches off the C drive

Run this in every PowerShell window **before installing packages**. The settings last
only until the window closes and change nothing system-wide.

```powershell
$cache = "D:\CodeGraph-AI\.cache"
New-Item -ItemType Directory -Force "$cache\pip", "$cache\npm", "$cache\tmp" | Out-Null
$env:PIP_CACHE_DIR    = "$cache\pip"
$env:npm_config_cache = "$cache\npm"
$env:TEMP             = "$cache\tmp"
$env:TMP              = "$cache\tmp"
```

## 8. Backend setup

A **virtual environment** is a private package folder for this project. Calling its
`python.exe` directly avoids PowerShell's script-activation restrictions.

```powershell
Set-Location D:\CodeGraph-AI\backend
py -3.10 -m venv .venv           # or: python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

Expected last line: `No broken requirements found.`

In VS Code: *Python: Select Interpreter* ->
`D:\CodeGraph-AI\backend\.venv\Scripts\python.exe`.

## 9. Backend tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Expected: 4 tests listed as `PASSED`, ending in `4 passed`.

| Test | Proves |
|---|---|
| `test_health_returns_ok` | Correct status, fields and timezone-aware time |
| `test_health_uses_injected_settings` | Settings can be swapped in tests |
| `test_unknown_host_is_rejected` | Foreign `Host` headers get HTTP 400 |
| `test_unknown_route_returns_404` | Unknown paths are not accidentally served |

## 10. Run the backend (terminal 1, leave open)

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Expected: `Uvicorn running on http://127.0.0.1:8000` and
`Application startup complete.`

`app.main:app` means "in module `app/main.py`, use the object `app`".
`--host 127.0.0.1` makes the server reachable only from your own computer.

## 11. Frontend setup (terminal 2)

Run the cache block from section 7 in this window first.

```powershell
Set-Location D:\CodeGraph-AI\frontend
npm.cmd ci
npm.cmd test
npm.cmd run build
npm.cmd run dev
```

- `npm ci` installs exactly the versions in `package-lock.json`.
- `npm test`: expected `Tests  3 passed (3)`.
- `build`: type-checks, then expected `built in ...`.
- `dev`: expected `Local: http://127.0.0.1:5173/`. Leave it running.

`npm.cmd` avoids the "running scripts is disabled" error that `npm` can raise.

The initial application is already written, so do **not** run `npm create vite`;
it would overwrite these files.

## 12. Verify connectivity (terminal 3)

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health   # direct to backend
Invoke-RestMethod http://127.0.0.1:5173/api/health   # through the Vite proxy
```

Both should show `status : ok`, `app_name : CodeGraph AI`, `version : 0.1.0`,
`python_version : 3.10.0` and a UTC timestamp.

Then:

1. Open http://127.0.0.1:5173. You should see a green **Backend connected** card.
2. Open http://127.0.0.1:8000/docs for FastAPI's interactive documentation
   (the docs page loads its styling from the internet).
3. Stop the backend with `Ctrl+C`, click **Check again**. A red **Backend
   unreachable** message mentioning HTTP 502 should appear.
4. Restart the backend, click **Check again**. It should turn green.

## 13. How the request travels

```
BackendStatus.tsx   useEffect calls fetchHealth()
  -> api.ts         Axios sends GET /api/health to port 5173
  -> vite.config.ts the proxy forwards it to port 8000
  -> main.py        host check, then route to the health router
  -> health.py      returns HealthResponse, serialised to JSON
  -> api.ts         checks the JSON shape
  -> BackendStatus  stores it in state; React redraws
```

## 14. Important code explained

- **`config.py`**: `BaseSettings` reads `CODEGRAPH_*` environment variables.
  `@lru_cache` builds the object once.
- **`health.py`**: `response_model` is a contract for the output.
  `Depends(get_settings)` is *dependency injection*: FastAPI supplies the argument,
  and a test can replace it.
- **`main.py`**: `create_app()` assembles middleware and routers.
  `TrustedHostMiddleware` stops a malicious website from reaching your local API by
  pointing its own domain name at your machine (DNS rebinding).
- **`vite.config.ts`**: with the proxy, the browser sees one origin, so no CORS rules
  are needed. The proxy exists only in development; deployment is decided later.
- **`api.ts`**: TypeScript types are not checked at runtime, so `isHealthResponse`
  validates the real data. `types/health.ts` must be kept in step with `health.py`.
- **`BackendStatus.tsx`**: one state value with three kinds (loading, online,
  offline) prevents contradictory screens. `AbortController` cancels stale requests.

## 15. Debugging

| Symptom | Fix |
|---|---|
| `py` not recognised | Use `python -m venv .venv` after checking `python --version` |
| `No module named app` | Run the command from `D:\CodeGraph-AI\backend` |
| `No module named uvicorn` | Use `.\.venv\Scripts\python.exe`, not plain `python` |
| pytest `INTERNALERROR ... _str_cache` | pytest 9.2.0 got installed; rerun the requirements install |
| `WinError 10013` or `10048` on port 8000 | Find the user: `Get-NetTCPConnection -LocalPort 8000` |
| `Port 5173 is already in use` | Close the other Vite window |
| `EBADENGINE` or Vite will not start | Upgrade Node (section 5) |
| `EPERM` during `npm ci` | Stop the dev server, close programs using the folder, retry |
| SSL or timeout errors installing | Check your network or proxy; do not disable certificate checks |

If something else fails, send me the command, the full error text, and the output of
`py -3.10 --version` and `node --version`.

## 16. Completion checklist

- [ ] `pip check` reports no broken requirements
- [ ] Backend: 4 tests pass
- [ ] Frontend: 3 tests pass and the build succeeds
- [ ] Both `Invoke-RestMethod` calls return `status : ok`
- [ ] Browser shows green, then red with the backend stopped, then green again

Reply "Phase 1 complete" (or paste the error) before Phase 2 starts.

## 17. Note on Python 3.10

Python 3.10 reached end of life in October 2026, and newer releases of some libraries
have dropped it (FastAPI 0.163+ requires 3.11). Phase 1 pins versions that work on
3.10.0. Moving to a newer Python (installable on D:) is worth deciding before Phase 5,
when the larger machine-learning packages arrive.

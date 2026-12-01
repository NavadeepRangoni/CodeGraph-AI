# Phase 8: Integration

## 1. Objective

Prove that the whole workflow works together, check it against your real models, and
make the application easy to start and diagnose.

The screens, API, graph and retrieval were connected in Phases 5 to 7. This phase adds:

| Addition | What it gives you |
|---|---|
| `scripts/smoke_test.py` | One command that runs the full workflow and writes a report |
| System checks panel | Shows a missing model or low disk space, and what to do |
| One-server mode | The backend serves the built frontend on port 8000 |
| `scripts/start.ps1` | Builds if needed and starts that server |
| `test_integration.py` | Automated end-to-end test over real HTTP |
| Fix | Rebuilding a project now clears chat answers that referred to the old graph |

## 2. The complete data flow

```
Browser
  upload ----------> ingestion ------> storage/projects/<id>/files
  Prepare project -> analyse (AST, Tree-sitter) -> analysis.json
                     build graph (NetworkX) -----> graph.json
                     index (chunks, embeddings) -> chunks.json + storage/chroma
  question --------> semantic + keyword + graph retrieval
                     -> numbered sources and flow -> Ollama -> grounding checks
  <----------------- answer, sources, flow, highlighted nodes and lines
```

Each step reads the previous step's result. Analysing again removes the graph, and a
rebuilt graph makes the index outdated, so old and new data are not mixed.

### Two ways to run

| Mode | Servers | Use for |
|---|---|---|
| Development | Backend (8000) and `npm run dev` (5173) | Changing code; the page updates live |
| One server | Backend only (8000) | Everyday use; rebuild after frontend changes |

In one-server mode the pages carry a **Content Security Policy**, a browser rule that
lets only this application's own scripts run.

## 3. New files

```
scripts/smoke_test.py   scripts/start.ps1
backend/app/web.py      backend/app/api/system.py
backend/tests/test_integration.py
frontend/src/components/SystemChecks.tsx (+ test)
```

`scripts/` is a new folder because these tools sit above both backend and frontend.

## 4. Install and test

Stop all servers. This overwrites these files; back up any you edited:

```
README.md
backend\requirements.txt
backend\app\config.py
backend\app\main.py
backend\tests\test_health.py
frontend\package.json
frontend\package-lock.json
frontend\src\pages\Analysis.tsx
frontend\src\pages\Home.tsx
frontend\src\services\projects.ts
frontend\src\types\api.ts
```

```powershell
Expand-Archive "$env:USERPROFILE\Downloads\CodeGraph-AI-phase8-update.zip" -DestinationPath D:\ -Force

$cache = "D:\CodeGraph-AI\.cache"
$env:TEMP="$cache\tmp"; $env:TMP="$cache\tmp"
$env:PIP_CACHE_DIR="$cache\pip"; $env:npm_config_cache="$cache\npm"

Set-Location D:\CodeGraph-AI\backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q

Set-Location D:\CodeGraph-AI\frontend
npm ci
npm test
```

Expected: `283 passed` and `24 passed`. No large downloads.

## 5. Run it

With Ollama running:

```powershell
Set-Location D:\CodeGraph-AI
powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1 -Build
```

`-ExecutionPolicy Bypass` applies to this one run only. Open
<http://127.0.0.1:8000>. The home page should show three green **System checks**.
Later you can leave out `-Build`.

## 6. Check it with your real models

Leave the server running. In a second PowerShell window:

```powershell
Set-Location D:\CodeGraph-AI
.\backend\.venv\Scripts\python.exe scripts\smoke_test.py
```

It uploads the sample projects, prepares them, searches, asks the Login question and
deletes the project. The report is saved in `storage\reports`.

| Line | Meaning |
|---|---|
| `PASS` / `FAIL` | A check with one right answer |
| `NOTE` | Information, including search results and the model's answer |

Expected last result: `RESULT all checks passed`. That does **not** judge quality.
Read the notes yourself:

1. Does the semantic search for "where are user credentials checked" show
   `auth_service.py` or `database.py`?
2. Does the answer follow the seven flow steps in order?
3. Does it describe the request from `api.ts` to `main.py` as likely or inferred?
4. Does it mention anything the code does not contain?

Then try one of your own projects (zip it first; leave out `node_modules` and `.venv`):

```powershell
.\backend\.venv\Scripts\python.exe scripts\smoke_test.py --zip D:\path\to\project.zip --keep
```

`--keep` leaves the project so you can inspect it in the browser. Reports contain
file names and answers about your code, so check them before sharing.

## 7. Important code explained

- **`web.serve_frontend`**: added after the API routes, because `/` would otherwise
  match everything. It also sets correct file types for JavaScript on Windows.
- **`api/system`**: asks the same components the app uses, so "ready" means usable.
- **`smoke_test.run_all`**: the same code runs in the automated test and against your
  server, so the script itself is tested.
- **`starlette>=1.1.0`**: older releases have a Windows file-serving flaw
  (CVE-2026-48818).

## 8. Limitations

- The automated test uses an untrained embedding model and a simulated Ollama. Real
  model quality is only visible in your smoke test.
- `start.ps1` has not been run: no PowerShell or Windows was available to me.
- One user, one computer. There is no login, so do not expose the port to a network.
- Long jobs have no progress percentage and cannot be cancelled.
- Reviewed by me only.

## 9. Debugging

| Symptom | Fix |
|---|---|
| `start.ps1` fails | Send me the message; meanwhile start the backend as in Phase 7 |
| `http://127.0.0.1:8000` shows "Not Found" | Run with `-Build`, then restart the server |
| Port 8000 in use | Stop the other backend window |
| A system check is amber | Follow its text, then press **Check** |
| Smoke test cannot reach the backend | Start the server first |
| A `FAIL` line | Send me the report file |

## 10. Completion checklist

- [ ] `283 passed` and `24 passed`
- [ ] The app opens on port 8000 with three green checks
- [ ] The smoke test passes; send me the report
- [ ] One of your own projects uploads, prepares and shows a sensible graph

Reply "Phase 8 complete" with the report, or paste the error, before Phase 9
(advanced features).

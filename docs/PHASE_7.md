# Phase 7: Frontend

## 1. Objective

Use everything from the browser: add a project, prepare it, explore its graph, read
file and relationship evidence, and ask questions.

## 2. The screens

**Home**: backend status, ZIP upload, local folder selection and the project list.

**Project**:

| Area | What it does |
|---|---|
| Top bar | "Prepare project" runs analyse, graph and search index in order |
| Left | File explorer. Click a file to inspect it |
| Middle | Graph: drag, zoom, pan, search, filter, file or function level |
| Right: Chat | Questions, answers, warnings, flow steps and sources |
| Right: Details | A node's contents and dependencies, or a relationship's evidence and source line |

In the graph, **solid green** lines are verified, **dashed amber** are inferred and
**dotted red** are unresolved. Inferred and unresolved lines are also labelled in
words. If several relationships share a line, it takes the weakest status.

Selecting a node highlights its direct connections. "Show neighbours" draws only
those. "Show execution flow" draws what can follow a function or endpoint. These are
possible paths from static analysis, not a recording of a run.

## 3. How the frontend works

```
Browser (React) -> services/projects.ts (Axios) -> /api on Vite (5173)
                -> proxy -> FastAPI (8000)
```

- **React** builds the screen from state: when data changes, the affected parts redraw.
- **TypeScript** checks that components use data in the expected shape.
  `types/api.ts` mirrors the backend's responses.
- **Axios** sends requests. Long jobs have no time limit.
- **React Flow** draws the interactive graph.
- **Dagre** calculates node positions in layers, so you do not place them yourself.
- **Tailwind** styles elements with short class names.
- The proxy makes the browser see one origin, so no CORS setup is needed.

Code and model answers are displayed as plain text, never as HTML.

## 4. Structure and changes

```
frontend/src/
  pages/       Home.tsx  Analysis.tsx
  components/  Dashboard  UploadPanel  FileExplorer  GraphCanvas  GraphNode
               GraphToolbar  FileDetails  EdgeDetails  ChatPanel  PipelineBar  ui
  services/    api.ts  projects.ts
  types/       api.ts  health.ts
  utils/       graphView.ts
```

| Change | Reason |
|---|---|
| `graphView.ts` | Choosing and positioning nodes is testable without a browser |
| `EdgeDetails`, `GraphToolbar`, `PipelineBar`, `UploadPanel`, `ui` | Keeps each component to one job |
| `projects.ts` | The health check stays separate from project requests |
| New endpoint `GET /api/projects/{id}/file?path=` | Needed for source previews. It reads only files recorded at upload and masks likely secrets |

New packages: `@xyflow/react` 12.12.1 and `@dagrejs/dagre` 3.1.4. Version 12 of React
Flow is used because version 13 was released only this month.

## 5. Install and test

Stop both servers. This overwrites these files; back up any you edited:

```
README.md
backend\app\api\projects.py
backend\app\config.py
backend\app\main.py
backend\app\models.py
backend\app\rag\chunker.py
backend\app\rag\redaction.py
backend\app\services\project_service.py
backend\tests\test_health.py
frontend\package.json
frontend\package-lock.json
frontend\src\App.tsx
frontend\src\components\BackendStatus.tsx
frontend\src\pages\Home.tsx
```

```powershell
Expand-Archive "$env:USERPROFILE\Downloads\CodeGraph-AI-phase7-update.zip" -DestinationPath D:\ -Force

$cache = "D:\CodeGraph-AI\.cache"
$env:TEMP="$cache\tmp"; $env:TMP="$cache\tmp"; $env:npm_config_cache="$cache\npm"

Set-Location D:\CodeGraph-AI\backend
.\.venv\Scripts\python.exe -m pytest -q

Set-Location D:\CodeGraph-AI\frontend
npm ci
npm test
npm run build
```

Expected: backend `278 passed`; frontend `22 passed`; the build ends with `built in`.

## 6. Run it

Window 1 (backend):

```powershell
Set-Location D:\CodeGraph-AI\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Window 2 (frontend):

```powershell
Set-Location D:\CodeGraph-AI\frontend
npm run dev
```

Keep Ollama running, and open <http://127.0.0.1:5173>.

### Walkthrough

1. Make a sample archive:
   `Compress-Archive D:\CodeGraph-AI\sample_projects\demo_shop, D:\CodeGraph-AI\sample_projects\demo_java D:\CodeGraph-AI\.cache\tmp\samples.zip -Force`
2. Upload that ZIP. The project page opens.
3. Select **Prepare project** and wait for "Search index: ready".
4. In **Chat**, ask: `Explain what happens when I click the Login button`.
5. The graph shows a top-to-bottom flow from `LoginForm` to `sqlite3.connect`. The
   `CALLS_API` line is dashed and marked inferred. A few extra steps may appear,
   depending on the embedding model.
6. Select flow step **[R3]**: Details shows its status, file, line and source.
7. In the file explorer open `LoginForm.tsx`: Details lists functions, imports,
   dependencies and source.
8. Go back to Projects and use **Choose a local folder** on `demo_shop`.

Without Ollama, tick **Evidence only** to get the flow and sources. Without the
embedding model, the graph and details still work; questions need the index.

## 7. Important code explained

- **`graphView.visibleGraph`**: picks what to draw. Over 150 nodes, it keeps the
  best connected and says how many are hidden.
- **`GraphCanvas`**: a new set of nodes is laid out again; highlighting or dragging
  keeps positions.
- **`useFile`**: ignores a late response for a file you have already left.
- **`UploadPanel.selectFolderFiles`**: leaves out ignored folders, obvious secret
  files and files over 1 MB before sending. The backend checks everything again.

## 8. Limitations

- Large projects show only part of the graph at once; use search and neighbours.
  Very large graphs may load slowly.
- Dragged positions are not saved. Reloading clears the chat.
- Answers appear when complete, not word by word. A request cannot be cancelled.
- The folder count of "left out" files includes only what the browser filtered.
- "Connect from here": choose it on one node, select another, then choose
  "Explain link from ...".
- The layout is designed for desktop screens; narrow screens stack the panels.
- Checked in Chromium on Linux with stand-in models, not on Windows or with real
  models. Reviewed by me only.

## 9. Debugging

| Symptom | Fix |
|---|---|
| "Backend unreachable" | Start the backend on port 8000 |
| Port 5173 in use | Close the other Vite window |
| `npm ci` version error | `node -v` must be 22.22.2+, 24.15+ or 26+ |
| "Creating the search index failed" | Follow the message; usually the embedding model download from Phase 5 |
| Blank page | Press F12, open Console and send me the red messages |
| Console shows 404 for graph | Normal before a project is prepared |

## 10. Completion checklist

- [ ] `278 passed` and `22 passed`, and the build succeeds
- [ ] Both upload methods work
- [ ] The Login question draws the flow with the inferred step dashed
- [ ] Clicking a node and a line shows details and source

Reply "Phase 7 complete" or paste the error before Phase 8 (integration).

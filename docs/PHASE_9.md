# Phase 9: Advanced functionality

## 1. Objective

Add six features on top of the analysis results and the knowledge graph:

| Feature | Question it answers |
|---|---|
| Impact analysis | If I change this, what may be affected? |
| Unused code detection | What does nothing appear to use? |
| Architecture documentation | Can I get a written overview of this project? |
| ML pipeline view | Where is data loaded, and where are models trained, saved and run? |
| Project comparison | What differs between two versions? |
| Incremental indexing | Can a new version be indexed without redoing everything? |

None of them uses the language model. No new packages are needed: the cache uses
SQLite, which is part of Python.

## 2. Folder structure (new files)

```
backend/app/advanced/
    impact.py   unused.py   docs.py   ml.py   compare.py
backend/app/services/insight_service.py
backend/app/api/insights.py
backend/app/rag/embedding_cache.py
backend/tests/test_insights.py   test_embedding_cache.py
frontend/src/components/
    InsightsPanel.tsx   ImpactReport.tsx   UnusedCode.tsx   MlPipeline.tsx
    ArchitectureDoc.tsx   CompareProjects.tsx   useReport.ts   insights.test.tsx
```

Data flow:

```
analysis.json + graph.json + stored files
        -> advanced/ (pure functions, nothing is executed)
        -> insight_service -> /api/projects/<id>/... -> Insights tab
```

The modules in `advanced/` only read data and return a result. That makes each one
easy to test and unable to damage a project.

## 3. Install

Stop all servers. The update overwrites these files, so back up any you edited:

```
README.md
backend\app\api\dependencies.py
backend\app\config.py
backend\app\main.py
backend\app\rag\models.py
backend\app\services\project_service.py
backend\app\services\rag_service.py
backend\tests\test_health.py
backend\tests\test_rag_api.py
frontend\package-lock.json
frontend\package.json
frontend\src\components\FileDetails.tsx
frontend\src\components\PipelineBar.tsx
frontend\src\components\panels.test.tsx
frontend\src\pages\Analysis.test.tsx
frontend\src\pages\Analysis.tsx
frontend\src\services\projects.ts
frontend\src\types\api.ts
```

```powershell
Expand-Archive "$env:USERPROFILE\Downloads\CodeGraph-AI-phase9-update.zip" -DestinationPath D:\ -Force

$cache = "D:\CodeGraph-AI\.cache"
$env:TEMP="$cache\tmp"; $env:TMP="$cache\tmp"
$env:PIP_CACHE_DIR="$cache\pip"; $env:npm_config_cache="$cache\npm"

Set-Location D:\CodeGraph-AI\frontend
npm ci
```

The Python packages are unchanged.

## 4. The code

All code is complete in the update archive. Section 7 explains the important parts.

## 5. What each feature does

### Impact analysis
Select a file, class, function, endpoint, database, model or library in the graph,
then **Impact of changing this**. The graph is walked backwards, from the thing you
change to everything that depends on it. Verified routes are searched first; an item
reached only through an inferred link is marked INFERRED. Unresolved links are never
followed, only counted.

### Unused code
**Insights > Unused code**. A function or class is listed when no call, render, event
binding or subclass was found. Entry points, tests, request handlers and decorated
code are left out. Results are split into "name appears nowhere else" and a weaker
group. Treat the whole list as things to check, never as things safe to delete: a
function passed as a value, such as `Depends(get_service)`, is listed in the weak
group.

### Architecture document
**Insights > Architecture** writes Markdown: overview, folders, a Mermaid dependency
diagram, endpoints and their callers, database and model use, most depended-on files,
circular imports and request flows. **Download .md** saves it. VS Code shows the
diagram if a Mermaid preview extension is installed; GitHub shows it directly.

### ML pipeline
**Insights > ML pipeline** lists calls by stage. VERIFIED means a named library
function is called (`joblib.load`). INFERRED means a guess from a method name or an
object's origin (`model.fit`). The stage order is conventional; it does not prove
that data flows between stages.

### Comparison
Upload both versions and prepare each (the graph is required). Open the newer one,
choose the earlier one under **Insights > Compare**. Files are matched by relative
path; one differing top folder (`app-v1/`, `app-v2/`) is ignored.

### Incremental indexing
Each chunk's vector is saved under a hash of its exact text and the model name, in
`D:\CodeGraph-AI\storage\embedding-cache.sqlite3`. Indexing embeds only chunks that
are not there. The top bar shows how many were embedded and reused.

- It speeds up **embedding only**. Analysis and graph building still run in full.
- A new version is a new upload. Keep the old project until the new one is indexed:
  deleting a project removes vectors that no other project uses.
- The file path is part of the text, so zip both versions with the same top folder
  name to get reuse.
- The first index after this update embeds everything.
- Size: roughly 2 KB per chunk (about 40 MB at the 20,000 chunk limit).

## 6. Run it

```powershell
Set-Location D:\CodeGraph-AI
powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1 -Build
```

`-Build` is required this time. Open <http://127.0.0.1:8000>. If the script fails,
use the two-terminal method from Phase 7.

Optional, the same reports from PowerShell (server running):

```powershell
$api = "http://127.0.0.1:8000/api/projects"
$p = (Invoke-RestMethod $api)[0].id          # the newest project
Invoke-RestMethod "$api/$p/unused" | ConvertTo-Json -Depth 5
Invoke-RestMethod "$api/$p/ml-pipeline" | ConvertTo-Json -Depth 6
Invoke-RestMethod "$api/$p/architecture" | Set-Content -Encoding utf8 D:\CodeGraph-AI\storage\ARCHITECTURE.md
$node = [uri]::EscapeDataString("function:demo_shop/backend/database.py::find_user")
Invoke-RestMethod "$api/$p/impact?node=$node" | ConvertTo-Json -Depth 5
```

The last command needs a project whose paths start with `demo_shop/`.

### Expected output for the sample project

Use **Local folder** and choose `D:\CodeGraph-AI\sample_projects\demo_shop`, then
**Prepare project**.

| Action | Expect |
|---|---|
| Impact of `find_user` | `authenticate`, `login` and `POST /api/login` VERIFIED; the frontend items INFERRED |
| Unused code | `LoginForm` appears: nothing in the sample renders it. `LoginRequest` is in the weak group because it is only used as a type |
| ML pipeline | "No machine-learning steps were recognised" |
| Architecture | Contains `POST /api/login` and `sqlite3.connect` |
| Compare | Upload the folder twice: 0 files changed, 0 added, 0 removed |
| Second index | 0 embedded, all reused |

## 7. Important code explained

- **`impact.analyze_impact`**: two breadth-first searches over incoming edges, first
  verified only, then verified and inferred. `EXPOSES_API` is the one edge read the
  other way, because an endpoint depends on its handler.
- **`unused.find_unused`**: combines graph edges (was it used?) with a word count of
  all stored text (is the name mentioned?). Neither alone is reliable.
- **`ml._file_steps`**: translates local names to library names using the file's
  imports (`pd.read_csv` becomes `pandas.read_csv`) before matching rules.
- **`compare._keys`**: gives nodes version-independent names, so an endpoint that
  moved to another line is not reported as removed and added.
- **`docs.code` and `docs.text`**: names come from uploaded code, so they are escaped
  before they enter Markdown. The browser shows the document as plain text.
- **`EmbeddingCache`**: a damaged cache is deleted and rebuilt; it never stops
  indexing.

## 8. Tests

```powershell
Set-Location D:\CodeGraph-AI\backend
.\.venv\Scripts\python.exe -m pytest -q

Set-Location D:\CodeGraph-AI\frontend
npm test
```

Expected: `301 passed` and `29 passed`.

## Limitations

- Static analysis misses reflection, dependency injection, configuration-driven
  wiring and callers outside the project, so impact lists can be incomplete and
  unused lists can be wrong.
- ML recognition covers a fixed list of libraries and calls.
- Renamed files appear in a comparison as removed and added.
- Long lists are shortened (impact 500, unused 200, pipeline 500, comparison 300).

## 9. Debugging

| Symptom | Fix |
|---|---|
| No **Insights** tab | Rebuild the frontend (`start.ps1 -Build`), then press Ctrl+F5 |
| "No graph found" | Press **Prepare project**, for both projects when comparing |
| Nothing reused | Check the top folder name matches and the old project still exists |
| Warning that the cache was reset | Harmless; that index embeds everything again |
| Anything else | Send the message and the backend window's output |

## 10. Completion checklist

- [ ] `301 passed` and `29 passed`
- [ ] Impact of `find_user` reaches the Login form, with inferred items marked
- [ ] The four Insights reports open
- [ ] Indexing a second copy reuses chunks

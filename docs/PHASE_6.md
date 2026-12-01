# Phase 6: Language model

## 1. Objective

Answer questions in plain English using a model that runs on your computer, with
every answer tied to numbered code and graph evidence you can check.

## 2. How it works

A language model predicts text. On its own it will happily describe code it has
never seen. **Grounding** limits that: it receives only the evidence found for your
question and is told to cite it. This reduces invented answers but cannot prevent
them, so the response also carries the evidence and automatic checks.

```
question
  -> retrieval (Phase 5): code chunks + graph relationships
  -> context.py: orders relationships into a flow, numbers code [S1] and steps [R1]
  -> prompts.py: rules + FLOW + SOURCES + question
  -> ollama_client.py -> Ollama (127.0.0.1:11434)
  -> grounding.py: check citations and names
  -> answer + sources + flow + highlight + warnings
```

- **Ollama** downloads and runs open models locally and offers a small web API.
- **Context window**: the model reads a limited number of **tokens** (word pieces).
  The backend requests 8,192 and sends at most 14,000 characters of evidence,
  leaving room for a 700-token answer. Code that does not fit is reported.
- **Temperature** 0.1 keeps wording predictable and close to the evidence.
- **Flow** is built by code from the graph, not written by the model. It is the most
  reliable part of a response. `INFERRED` steps stay labelled.
- **Prompt injection**: a comment in a project could try to instruct the model. The
  prompt tells it to treat code as data. That lowers the risk but does not remove it.
  The model here has no tools, so it can only produce text.

### The response

| Field | Meaning |
|---|---|
| `answer` | The model's text; empty for previews or when there is no evidence |
| `sources` | Code shown to the model: file, lines, symbol, text |
| `flow` | Ordered relationships with status, file and line |
| `highlight` | Node and edge ids for the graph view (Phase 7) |
| `grounding` | `cited`, `uncited`, `invalid_citations` or `not_generated` |
| `cited` | Evidence ids the answer used that exist |
| `warnings` | Inferred steps, invented citations, unknown files or names, truncation |

`cited` means the citations exist. It does **not** mean the statements are correct.

## 3. New structure

```
backend/app/llm/
  models.py  ollama_client.py  prompts.py  context.py  grounding.py
backend/app/services/llm_service.py
backend/app/api/llm.py
backend/tests/test_llm.py
```

| Addition to your structure | Reason |
|---|---|
| `context.py` | Choosing and ordering evidence is separate from wording the prompt |
| `grounding.py` | Checking answers is separate from producing them |
| `llm_service.py` | Connects retrieval, graph and model |

## 4. Install

| Item | Space |
|---|---|
| Ollama | at least 4 GB |
| `qwen2.5-coder:1.5b` (default) | about 1 GB |
| `qwen2.5-coder:7b` (optional) | about 4.7 GB |

Keep about 5 GB free on D (9 GB for the larger model). Sizes:
<https://docs.ollama.com/windows> and <https://ollama.com/library/qwen2.5-coder>.

### 4.1 Install Ollama on D

1. Download `OllamaSetup.exe` from <https://ollama.com/download/windows> and save it
   to `D:\Downloads`.
2. Set the model folder **before** downloading any model, then install:

```powershell
New-Item -ItemType Directory -Force D:\Ollama\models | Out-Null
[Environment]::SetEnvironmentVariable("OLLAMA_MODELS", "D:\Ollama\models", "User")
Start-Process D:\Downloads\OllamaSetup.exe -ArgumentList '/DIR="D:\Ollama"' -Wait
```

3. Quit Ollama from its tray icon, start it again from the Start menu, and open a
   **new** PowerShell window.

```powershell
$env:OLLAMA_MODELS          # should print D:\Ollama\models
ollama --version
ollama pull qwen2.5-coder:1.5b
ollama list
Get-ChildItem D:\Ollama\models
```

Ollama keeps logs and downloaded updates in `%LOCALAPPDATA%\Ollama` on C.

### 4.2 Update the project

Stop the backend. This overwrites these files; back up any you edited:

```
README.md
backend\requirements.txt
backend\app\config.py
backend\app\main.py
backend\app\api\dependencies.py
backend\app\graph\graph_queries.py
backend\app\rag\graph_retriever.py
backend\app\services\rag_service.py
backend\tests\test_health.py
```

```powershell
Expand-Archive "$env:USERPROFILE\Downloads\CodeGraph-AI-phase6-update.zip" -DestinationPath D:\ -Force

$cache = "D:\CodeGraph-AI\.cache"
$env:PIP_CACHE_DIR="$cache\pip"; $env:TEMP="$cache\tmp"; $env:TMP="$cache\tmp"

Set-Location D:\CodeGraph-AI\backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

No new Python packages. Expected: `270 passed`. The tests do not need Ollama.

To use the larger model, set it in that window before starting the backend:
`$env:CODEGRAPH_OLLAMA_MODEL = "qwen2.5-coder:7b"` (and pull it first).

## 5. Try it (second PowerShell window)

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/llm/status

$work = "D:\CodeGraph-AI\.cache\tmp\p6"
New-Item -ItemType Directory -Force $work | Out-Null
Compress-Archive D:\CodeGraph-AI\sample_projects\demo_shop, D:\CodeGraph-AI\sample_projects\demo_java "$work\samples.zip" -Force

$project = curl.exe -s -F "file=@$work\samples.zip" http://127.0.0.1:8000/api/projects/upload | ConvertFrom-Json
$base = "http://127.0.0.1:8000/api/projects/$($project.id)"
Invoke-RestMethod -Method Post "$base/analyze" | Out-Null
Invoke-RestMethod -Method Post "$base/graph/build" | Out-Null
Invoke-RestMethod -Method Post "$base/index" | Out-Null

function Send($url, $data) {
  Invoke-RestMethod -Method Post "$base/$url" -ContentType "application/json" `
    -TimeoutSec 600 -Body ($data | ConvertTo-Json)
}

# 1. Evidence only, no model
$p = Send "ask" @{ question = "Explain what happens when I click the Login button"; preview = $true }
$p.flow | Format-Table id, status, type, from_label, to_label -AutoSize -Wrap
$p.sources | Format-Table id, path, symbol, start_line -AutoSize

# 2. The answer
$a = Send "ask" @{ question = "Explain what happens when I click the Login button" }
$a.answer
$a.grounding
$a.warnings
```

Expected from `llm/status`: `reachable` and `installed` are `True`.

The flow should include these seven steps (a few other relationships may differ
because hybrid search depends on the embedding model):

| Status | Type | Reaches |
|---|---|---|
| VERIFIED | HANDLES_EVENT | `handleLogin` |
| VERIFIED | CALLS | `login` in `api.ts` |
| **INFERRED** | CALLS_API | `POST /api/login` |
| VERIFIED | EXPOSES_API | `login` in `main.py` (shown from endpoint to handler) |
| VERIFIED | CALLS | `authenticate` |
| VERIFIED | CALLS | `find_user` |
| VERIFIED | CONNECTS_TO_DATABASE | `sqlite3.connect` |

The answer text varies and I could not run a real model, so compare it with the flow
yourself. The first reply can be slow while the model loads.

Other explanations:

```powershell
(Send "explain" @{ node_id = "file:demo_shop/backend/auth_service.py" }).answer

(Send "explain" @{ node_id = "function:demo_shop/backend/main.py::login" }).answer

(Send "explain/connection" @{
  source = "file:demo_shop/frontend/src/api.ts"
  target = "file:demo_shop/backend/database.py" }).answer
```

## 6. API

| Method and path | Body |
|---|---|
| `GET /api/llm/status` | none |
| `POST /api/projects/{id}/ask` | `question`, optional `mode`, `limit`, `preview` |
| `POST /api/projects/{id}/explain` | `node_id` of a file, class, function or endpoint |
| `POST /api/projects/{id}/explain/connection` | `source`, `target` node ids |

503: Ollama or the model is not ready (the message says what to do). 502: the model
failed or timed out. 404: project, index or node missing. 409: index outdated.

## 7. Important code explained

- **`ollama_client`**: accepts only addresses on this computer, ignores proxy
  settings, refuses cloud models and limits reply size.
- **`context.order_flow`**: starts where nothing leads in and follows each chain, so
  a request reads from button to database.
- **`context.build_context`**: adds evidence by relevance until the size limit.
- **`llm_service.connection`**: when the graph has no link, it says so and does not
  ask the model, so no connection can be invented.
- **`grounding.check_answer`**: flags citations, file names and backticked code
  names that are not in the evidence.

## 8. Limitations

- A small model can misread code, skip steps or state things too confidently, even
  with valid citations. Read the sources.
- The checks cannot detect a false sentence that uses real names and citations.
- Large files and long flows are cut to fit; check the warnings.
- Answers arrive all at once, not word by word, and on a CPU may take minutes.
- Each question is independent; there is no conversation memory yet.
- Not tested with a real Ollama server or model: replies were simulated. Tested on
  Linux only, and reviewed by me only.

## 9. Debugging

| Symptom | Fix |
|---|---|
| `reachable : False` | Start the Ollama app; open <http://127.0.0.1:11434> |
| `installed : False` | `ollama pull qwen2.5-coder:1.5b` |
| Model downloaded to C | Check `OLLAMA_MODELS`, restart Ollama, pull again, delete the old copy |
| `ollama` is not recognised | Open a new PowerShell window |
| 502 mentioning memory | Close other programs or use the 1.5b model |
| Timeout | `$env:CODEGRAPH_LLM_TIMEOUT_SECONDS = "1200"`, then restart the backend |

## 10. Completion checklist

- [ ] `270 passed`
- [ ] `llm/status` shows the model installed
- [ ] The preview flow contains the seven steps
- [ ] The Login answer matches the flow and sources (send me the output)

Reply "Phase 6 complete" or paste the error before Phase 7 (frontend).

# Phase 5: Retrieval (RAG)

## 1. Objective

Given a question, find the pieces of code that help answer it, with their file and
line numbers. No language model writes answers yet; that is Phase 6.

## 2. How it works

**RAG** (retrieval-augmented generation) means: first *retrieve* relevant material,
then give only that material to a language model. A project is too large to hand
over whole, and an answer tied to retrieved lines can be checked.

### Chunks

Files are cut along function and class boundaries, so a result is a meaningful unit.
Chunks are at most 700 characters. Longer functions are split with two overlapping
lines. Decorators stay with their function. Other files are cut by lines.

### Embeddings and ChromaDB

An **embedding** is a list of numbers representing a text's meaning. The model
`all-MiniLM-L6-v2` (Sentence Transformers, running on your CPU) produces 384 numbers.
Similar texts get vectors pointing in similar directions, measured by **cosine
similarity**. **ChromaDB** is a local vector database that stores them and finds the
nearest ones. It is embedded in the backend, so there is no server to run.

The model is general-purpose, not trained specifically for code, and reads about 256
tokens, so the end of a dense chunk may be ignored. That is one reason for using
three methods.

### The four modes

| Mode | Finds | Good at | Weak at |
|---|---|---|---|
| `semantic` | Similar meaning | Different wording | Exact names |
| `keyword` | Shared words (BM25 ranking) | Exact names; `handleLogin` also matches "login" | Synonyms |
| `graph` | Name matches, then connected code | Following a flow across files | Questions naming nothing in the code |
| `hybrid` (default) | All three combined | General questions | Slightly less predictable |

**Graph retrieval** picks up to five nodes whose names match the question (words
like "click" favour event handlers). It then follows graph edges outwards, always
expanding the best candidate next. Each hop lowers the score, `INFERRED` edges lower
it more, and `UNRESOLVED` edges are never followed. It also looks one step back to
show who calls a starting point.

**Hybrid retrieval** cannot add raw scores, because their scales differ. It uses
*reciprocal rank fusion*: each method gives `weight / (60 + rank)` points. Code
ranked well by several methods rises. The closest semantic matches also serve as
extra starting points for the graph.

### Reading a result

| Field | Meaning |
|---|---|
| `chunk` | Code, file path, start and end line, symbol, graph node id |
| `found_by`, `reasons` | Which methods found it and why |
| `similarity` | Cosine similarity, when found semantically. It is not a probability |
| `score` | For ordering within one response only |
| `path_status` | Weakest graph relationship followed to reach it: `VERIFIED` or `INFERRED`. Empty when it matched directly |
| `relationships` | How the visited nodes connect, each with status, file and line |

`path_status` describes the path from a *starting point*, not from your question. A
starting point is a guess based on names or meaning. To see whether two particular
things are connected, check `relationships` or the Phase 4 `graph/path` query.

## 3. Data flow and structure

```
POST /api/projects/{id}/index
  api/rag.py -> services/rag_service.py
      rag/chunker.py (+ redaction.py)   files + analysis -> chunks
      rag/embedder.py                   chunks -> vectors
      rag/vector_store.py               storage/chroma/
      projects/<id>/chunks.json, rag.json

POST /api/projects/{id}/search
  rag/retriever.py
      semantic: embedder + vector_store
      keyword:  rag/keyword.py
      graph:    rag/graph_retriever.py -> graph/graph_queries.py
```

| Addition to your structure | Reason |
|---|---|
| `redaction.py` | Masks likely secrets before anything is embedded or stored in the index |
| `keyword.py` | A small BM25 search, so no extra package is needed |
| `graph_retriever.py`, `retriever.py` | Graph traversal and combining results are separate jobs |
| `download_model.py` | The only code that downloads a model, run by you on purpose |

All generated data stays under `D:\CodeGraph-AI\storage` (`models`, `chroma`,
`projects`). The frontend is unchanged until Phase 7.

## 4. Install

| Item | Download | Space (approx.) |
|---|---|---|
| Python packages | about 280 MB | about 1 GB (PyTorch is the largest) |
| pip cache (removable) | none extra | up to 280 MB |
| Embedding model | about 92 MB | about 92 MB |

Keep about 1.5 GB free on D. Stop the backend. This overwrites these files; back up
any you edited:

```
README.md
backend\requirements.txt
backend\app\config.py
backend\app\main.py
backend\app\api\dependencies.py
backend\app\api\projects.py
backend\app\graph\graph_queries.py
backend\tests\test_health.py
```

```powershell
Get-PSDrive D
Expand-Archive "$env:USERPROFILE\Downloads\CodeGraph-AI-phase5-update.zip" -DestinationPath D:\ -Force

$cache = "D:\CodeGraph-AI\.cache"
New-Item -ItemType Directory -Force "$cache\tmp" | Out-Null
$env:PIP_CACHE_DIR="$cache\pip"; $env:TEMP="$cache\tmp"; $env:TMP="$cache\tmp"

Set-Location D:\CodeGraph-AI\backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m app.rag.download_model
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Expected: `No broken requirements found.`, `239 passed`, and `Done.` from the model
download. The tests need no model. The download fetches one fixed revision of the
model into `storage\models`; after that, indexing and search work offline.

To reclaim the pip cache: `Remove-Item -Recurse -Force D:\CodeGraph-AI\.cache\pip`.

## 5. Try it (second PowerShell window)

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/rag/model

$work = "D:\CodeGraph-AI\.cache\tmp\p5"
New-Item -ItemType Directory -Force $work | Out-Null
Compress-Archive D:\CodeGraph-AI\sample_projects\demo_shop, D:\CodeGraph-AI\sample_projects\demo_java "$work\samples.zip" -Force

$project = curl.exe -s -F "file=@$work\samples.zip" http://127.0.0.1:8000/api/projects/upload | ConvertFrom-Json
$base = "http://127.0.0.1:8000/api/projects/$($project.id)"

Invoke-RestMethod -Method Post "$base/analyze" | Out-Null
Invoke-RestMethod -Method Post "$base/graph/build" | Out-Null
Invoke-RestMethod -Method Post "$base/index"

function Search($question, $mode) {
  $body = @{ query = $question; mode = $mode } | ConvertTo-Json
  Invoke-RestMethod -Method Post "$base/search" -ContentType "application/json" -Body $body
}

$r = Search "Explain what happens when I click the Login button" "graph"
$r.hits | ForEach-Object {
  [pscustomobject]@{ file=$_.chunk.path; line=$_.chunk.start_line; symbol=$_.chunk.symbol; path=$_.path_status }
} | Format-Table -AutoSize
$r.relationships | Format-Table type, status, source_file, line -AutoSize
```

Expected from `rag/model`: `ready : True`. From `index`: `chunk_count` 19,
`files_indexed` 9.

Expected hits in `graph` mode (this mode does not depend on the model):

| File | Symbol | Path |
|---|---|---|
| `LoginForm.tsx` | `LoginForm.handleLogin` | |
| `api.ts` | `login` | VERIFIED |
| `main.py` | `LoginRequest` | |
| `main.py` | `login` | |
| `LoginForm.tsx` | (imports) | |
| `auth_service.py` | `authenticate` | VERIFIED |
| `LoginForm.tsx` | `LoginForm` | VERIFIED |
| `database.py` | `find_user` | VERIFIED |

The relationships include `HANDLES_EVENT`, `CALLS`, `EXPOSES_API` and
`CONNECTS_TO_DATABASE` as `VERIFIED`, and `CALLS_API` as `INFERRED`. `main.py`
`login` matched by name, so its path is empty; that does not make the browser request
to it verified.

Now try the model:

```powershell
(Search "where are user credentials checked" "semantic").hits |
  ForEach-Object { "{0:N2}  {1}  {2}" -f $_.similarity, $_.chunk.path, $_.chunk.symbol }
(Search "Explain what happens when I click the Login button" "hybrid").hits |
  ForEach-Object { "$($_.chunk.path)  $($_.chunk.symbol)  [$($_.found_by -join ', ')]" }
```

Semantic and hybrid ordering depends on the real model, which I could not run, so
there is no expected table. `authenticate` or the login code should rank near the
top. Please send me this output with your confirmation.

## 6. API

| Method and path | Purpose |
|---|---|
| `GET /api/rag/model` | Is the model downloaded? |
| `POST /api/projects/{id}/index` | Build or rebuild the index |
| `GET /api/projects/{id}/index` | `indexed`, `current` and details |
| `POST /api/projects/{id}/search` | `{"query": "...", "mode": "hybrid", "limit": 8}` |

Order: upload, analyze, graph/build, index, search. 404: a step is missing. 409: the
index is outdated, so index again. 422: bad request or nothing to index. 503: model
unavailable. Deleting a project removes its vectors.

## 7. Important code explained

- **`embedder`**: loads only from the local folder, never runs code shipped with a
  model, and reads weights in the `safetensors` format.
- **`vector_store`**: passes `embedding_function=None`, so ChromaDB does not download
  its own default model. Its telemetry is turned off.
- **`rag_service.index`**: computes all vectors before replacing the old index.
  `rag.json` is written last, so a half-built index is not used.
- **Staleness**: the index remembers which graph and model built it.
- **`redaction`**: masks quoted values assigned to names such as `password` or
  `api_key`, URL logins and common token formats, without moving line numbers.

## 8. Limitations

- Retrieval can miss relevant code or return irrelevant code. It always returns the
  nearest semantic matches, even for an unrelated question.
- Secret masking is pattern matching. It can miss secrets (for example a password
  passed as an unnamed argument) and can mask harmless text. The stored original
  files are not changed.
- Questions in languages other than English will work poorly with this model.
- Indexing runs inside one web request. The limit is 20,000 chunks; a large project
  may take several minutes on a CPU. Searches wait while indexing runs.
- ChromaDB may leave small folders in `storage\chroma` after deletion.
- Tested on Linux only. The real Sentence Transformers and ChromaDB libraries were
  exercised with a tiny untrained model, not the real one.
- This phase was reviewed by me only, with no independent review.

## 9. Debugging

| Symptom | Fix |
|---|---|
| `No module named chromadb` or `torch` | Rerun the install with the venv's Python |
| Install error mentioning a long path | Enable Windows long paths (administrator), then reinstall |
| `DLL load failed` importing torch | Install the latest Microsoft Visual C++ x64 Redistributable |
| `No space left on device` | Check D and C free space; confirm the three cache variables are set in this window |
| Model download fails | Check your connection or proxy and run the command again |
| 503 from `index` | Run `python -m app.rag.download_model` from `backend`; send me the message if it persists |
| 409 from `search` | Run `index` again |

## 10. Completion checklist

- [ ] `239 passed`
- [ ] The model downloads and `rag/model` shows `ready : True`
- [ ] The sample project indexes with 19 chunks
- [ ] The graph search matches section 5
- [ ] Semantic and hybrid searches return sensible code (send me the output)

Reply "Phase 5 complete" or paste the error before Phase 6 (the language model). I
will explain Ollama model sizes before you download one.

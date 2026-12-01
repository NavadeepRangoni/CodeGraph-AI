# Phase 2: File ingestion

## 1. Objective

Accept a project (ZIP or chosen folder), store only the files that are safe and useful,
and describe them: hierarchy, languages, configuration files, declared frameworks.
Nothing uploaded is ever executed. No code parsing yet (Phase 3).

## 2. Data flow

```
POST /api/projects/upload        POST /api/projects/folder
        |  middleware.py: host, origin, charset, body size  |
        v                                                   v
   zip_handler.py  ---------->  importer.py  <---------- upload.py
   archive checks               per-file rules (security.py, file_filters.py)
                                     |  writes accepted files only
                                     v
                    project_service.py (staging folder)
                      file_scanner.py        files, sizes, lines, tree
                      language_detector.py   language, config files
                      framework_detector.py  manifests -> frameworks
                                     |  project.json, then one rename
                                     v
                    storage/projects/<id>/
```

## 3. New and changed structure

```
backend/app/
  models.py                  NEW  shared data shapes
  main.py, config.py         changed
  api/ upload.py projects.py middleware.py dependencies.py
  ingestion/ zip_handler.py importer.py file_scanner.py
             language_detector.py framework_detector.py
  services/project_service.py
  utils/ security.py file_filters.py
backend/tests/  conftest.py, test_security, test_file_filters, test_zip_handler,
                test_detection, test_projects_api, test_hardening
sample_projects/demo_shop/   small login app to practise on
```

Additions to your proposed structure:

| File | Reason |
|---|---|
| `ingestion/importer.py` | ZIP and folder uploads share one gate, so rules cannot differ |
| `ingestion/framework_detector.py` | Framework detection is separate from language detection |
| `models.py` | One definition of the data used by several layers |
| `api/middleware.py`, `api/dependencies.py` | Request guards and injected services |

## 4. Install and test

Stop the backend (`Ctrl+C`). Download `CodeGraph-AI-phase2-update.zip`. It overwrites
`README.md`, `backend\requirements.txt`, `backend\app\config.py`,
`backend\app\main.py` and `backend\tests\test_health.py`. If you edited any of them,
back them up first.

```powershell
Expand-Archive "$env:USERPROFILE\Downloads\CodeGraph-AI-phase2-update.zip" -DestinationPath D:\ -Force

$cache = "D:\CodeGraph-AI\.cache"
$env:PIP_CACHE_DIR="$cache\pip"; $env:TEMP="$cache\tmp"; $env:TMP="$cache\tmp"

Set-Location D:\CodeGraph-AI\backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

New packages: `python-multipart` (reads file uploads) and `tomli` (reads
`pyproject.toml` on Python 3.10). Both are small.

Expected test result: `128 passed`.

## 5. Try it (second window)

Make a practice ZIP that contains a fake secret and a dependency folder:

```powershell
$work = "D:\CodeGraph-AI\.cache\tmp\demo"
New-Item -ItemType Directory -Force $work | Out-Null
Copy-Item D:\CodeGraph-AI\sample_projects\demo_shop $work -Recurse -Force
Set-Content "$work\demo_shop\.env" "API_SECRET=not-a-real-secret"
New-Item -ItemType Directory -Force "$work\demo_shop\node_modules\x" | Out-Null
Set-Content "$work\demo_shop\node_modules\x\index.js" "module.exports = 1"
Compress-Archive "$work\demo_shop" "$work\demo_shop.zip" -Force

$json = curl.exe -s -F "file=@$work\demo_shop.zip" http://127.0.0.1:8000/api/projects/upload
$project = $json | ConvertFrom-Json
$project | Select-Object name, file_count, total_bytes
$project.languages
$project.frameworks | Format-Table
$project.skipped.items | Format-Table
```

Expected:

- `file_count` 7
- languages: Python 3, TypeScript 2, JSON 1
- frameworks: FastAPI and Pydantic (from `requirements.txt`), React (`package.json`)
- skipped: `.env` as `secret_file`, `node_modules/` as `ignored_directory`

Then:

```powershell
$id = $project.id
Invoke-RestMethod "http://127.0.0.1:8000/api/projects/$id/tree" | ConvertTo-Json -Depth 10
Invoke-RestMethod http://127.0.0.1:8000/api/projects
Get-ChildItem "D:\CodeGraph-AI\storage\projects\$id\files" -Recurse -Force   # no .env

# Folder-style upload: one "paths" entry per file, in the same order
curl.exe -F "paths=demo/main.py" -F "files=@$work\demo_shop\backend\main.py" http://127.0.0.1:8000/api/projects/folder

Invoke-RestMethod -Method Delete "http://127.0.0.1:8000/api/projects/$id"
```

You can also upload from http://127.0.0.1:8000/docs using **Try it out**.

## 6. API

| Method and path | Purpose | Success |
|---|---|---|
| `POST /api/projects/upload` | ZIP in field `file`, optional `name` | 201 |
| `POST /api/projects/folder` | Repeated `files` and `paths`, optional `name` | 201 |
| `GET /api/projects` | List projects | 200 |
| `GET /api/projects/{id}` | Files, languages, frameworks, skip report | 200 |
| `GET /api/projects/{id}/tree` | Nested hierarchy | 200 |
| `DELETE /api/projects/{id}` | Delete stored copy | 204 |

Errors: 400 bad or unsafe upload, 403 foreign origin, 404 unknown project, 413 too
large, 415 non-UTF-8 request, 507 disk full.

### Local folder selection

The server never accepts a directory path such as `C:\Users\...`. If it did, anything
able to call the API could ask it to read any folder. Instead, you pick a folder in the
browser and the browser sends those files. The picker button arrives with the Phase 7
UI; the endpoint is ready now.

## 7. Security, and the attack each rule stops

| Rule | Attack or problem |
|---|---|
| Reject `..`, absolute and drive paths; whole archive refused | "Zip Slip": writing outside the project |
| Never use `extractall`; skip links | Links pointing at your own files |
| Count real bytes; ratio, entry and total limits; read budget | ZIP bombs |
| Only "stored" and "deflate" compression | BZIP2/LZMA memory exhaustion on 3.10 |
| Check the ZIP index size before parsing it | Millions of entries |
| Skip secret names and obvious key content, never written | Leaking credentials into the index and later the LLM |
| Skip Windows device names; limit path length | `CON`, `NUL`, 260-character limit |
| Origin check on POST and DELETE | A website making your browser call the local API |
| UTF-8 only | Slow or crashing text codecs |
| Staging folder, then rename | Half-imported projects |

Default limits (in `config.py`, override with `CODEGRAPH_...` variables): request
100 MB, 50,000 entries, 300 MB accepted, 600 MB decompressed, 1 MB per file.

## 8. Important code explained

- **`safe_relative_path`** treats every name as hostile text: normalise slashes, reject
  escapes, check each part. `resolve_inside` then confirms the final location.
- **`ProjectImporter.add`** takes a *function* that opens the file. Name checks run
  first, so a secret or ignored file is never decompressed.
- **`extract_zip`** first validates all names, so a hostile archive writes nothing. It
  copies the upload into a normal temporary file because Python 3.10's upload object
  lacks a method `zipfile` needs.
- **`create_app`'s lifespan** moves temporary files into `storage\tmp`, off drive C.
- **`framework_detector`** reports what a manifest *declares*, with that file as
  evidence. Declared does not mean used; Phase 3 checks imports.

## 9. Known limitations

- Secret detection is pattern-based. It will miss, for example, a password typed
  directly into source code. Do not treat it as a secret scanner.
- Folders named `build`, `dist` or `target` are ignored even if they hold real source.
- Files over 1 MB, minified files and lock files are not stored.
- Frameworks are detected only from the listed manifest types and a curated name list.
- The API has no login; keep it bound to `127.0.0.1`.
- Developed and tested on Linux. Windows behaviour needs your run.

## 10. Debugging

| Symptom | Fix |
|---|---|
| `No module named tomli` / `multipart` | Rerun the requirements install with the venv's Python |
| `No indexable files were found (...)` | The bracket lists why files were skipped |
| `path_too_long` skips | Expected for very deep paths; see `max_path_length` |
| `Origin not allowed` | Use the app on `127.0.0.1` or `localhost`, ports 5173 or 8000 |
| `PermissionError` when finishing an upload | Antivirus may be holding a new file; retry, and send me the error |
| Project missing from the list | Its `project.json` is absent or damaged; upload again |

## 11. Completion checklist

- [ ] `128 passed`
- [ ] Demo upload shows 7 files, and `.env` and `node_modules/` as skipped
- [ ] No `.env` under `storage\projects\<id>\files`
- [ ] Tree, list, folder upload and delete work
- [ ] The Phase 1 page still shows **Backend connected** (version 0.2.0)

Reply "Phase 2 complete" or paste the error before Phase 3 (code analysis).

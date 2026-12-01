# Run CodeGraph AI on your Windows desktop

Needs Python 3.10, Node.js 22.22.2+ (22.x), 24.15.0+ (24.x) or 26+, and free space on D.

## 1. Extract

```powershell
Expand-Archive "$env:USERPROFILE\Downloads\CodeGraph-AI-full.zip" -DestinationPath D:\ -Force
```

If `D:\CodeGraph-AI` already exists, this overwrites the program files and keeps your
`.venv`, `node_modules` and `storage` folders. Back up any file you edited.

## 2. Install (first time, and after updates)

```powershell
$cache = "D:\CodeGraph-AI\.cache"
New-Item -ItemType Directory -Force "$cache\pip","$cache\npm","$cache\tmp" | Out-Null
$env:PIP_CACHE_DIR="$cache\pip"; $env:npm_config_cache="$cache\npm"
$env:TEMP="$cache\tmp"; $env:TMP="$cache\tmp"

Set-Location D:\CodeGraph-AI\backend
if (-not (Test-Path .venv)) { py -3.10 -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q          # expected: 301 passed

Set-Location D:\CodeGraph-AI\frontend
npm.cmd ci
npm.cmd test                                     # expected: 29 passed
```

## 3. Models (first time only)

Embedding model (see [Phase 5](PHASE_5.md) for its size):

```powershell
Set-Location D:\CodeGraph-AI\backend
.\.venv\Scripts\python.exe -m app.rag.download_model
```

Language model: install Ollama on D and pull `qwen2.5-coder:1.5b` as described in
[Phase 6](PHASE_6.md), including the storage requirements.

## 4. Start

```powershell
Set-Location D:\CodeGraph-AI
powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1 -Build
```

Open <http://127.0.0.1:8000>. All three **System checks** should be green.

## 5. Check the whole workflow

In a second PowerShell window, with the server running:

```powershell
Set-Location D:\CodeGraph-AI
.\backend\.venv\Scripts\python.exe scripts\smoke_test.py
```

Expected last line: `RESULT all checks passed`. The report is saved in `storage\reports`.
For the Phase 9 features, follow [Phase 9](PHASE_9.md), section 6.

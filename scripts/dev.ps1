$ErrorActionPreference = "Stop"

$py = if (Test-Path ".venv\Scripts\python.exe") { ".\.venv\Scripts\python.exe" } else { "python" }
Write-Host "Starting ULTRON API on http://127.0.0.1:8000 (docs at /docs)..."
& $py -m uvicorn ultron_api.main:app --host 127.0.0.1 --port 8000 --reload

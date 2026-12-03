# Windows equivalent of the Makefile (PowerShell 5.1+).
#   powershell -File scripts/dev.ps1            # = make dev
#   powershell -File scripts/dev.ps1 test|eval|build|backend
param([string]$Target = "dev", [int]$Port = 8000)

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Py = @(".venv\Scripts\python.exe", "venv\Scripts\python.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Py) { $Py = "python" }

switch ($Target) {
    "dev" {
        # Backend in a second window (so its reload logs stay readable), Vite in this one.
        $backend = Start-Process -PassThru -FilePath (Resolve-Path $Py) `
            -ArgumentList "-m", "uvicorn", "backend.main:app", "--reload", "--port", "$Port" -WorkingDirectory $Root
        try {
            Set-Location frontend
            npm run dev
        } finally {
            Stop-Process -Id $backend.Id -ErrorAction SilentlyContinue
        }
    }
    "backend" { & $Py -m uvicorn backend.main:app --reload --port $Port }
    "build"   { Set-Location frontend; npm run build }
    "test"    { & $Py -m pytest -q }
    "eval"    { & $Py -m eval.run --provider replay }
    default   { Write-Error "Unknown target '$Target'. Use dev, backend, build, test or eval." }
}

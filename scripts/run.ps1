$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Find-Python {
  foreach ($candidate in @(
    "$Root\.venv\Scripts\python.exe",
    (Join-Path (Split-Path -Parent $Root) "ai-quota-bridge\.venv\Scripts\python.exe"),
    (Get-Command py -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source)
  )) {
    if ($candidate -and (Test-Path $candidate)) { return $candidate }
  }
  throw "Python not found. Install Python 3.12+ or reuse ai-quota-bridge .venv."
}

if (-not (Test-Path "$Root\.venv\Scripts\python.exe")) {
  $bootstrap = Find-Python
  & $bootstrap -m venv "$Root\.venv"
  & "$Root\.venv\Scripts\python.exe" -m pip install -U pip
  & "$Root\.venv\Scripts\python.exe" -m pip install -r "$Root\requirements.txt"
}

& "$Root\.venv\Scripts\python.exe" -m src

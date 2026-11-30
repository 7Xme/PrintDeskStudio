#requires -Version 5.1
# Launch PrintDesk Studio from the project virtual environment.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $python)) {
    $python = Join-Path $root ".venv\Scripts\python.exe"
}
if (-not (Test-Path $python)) {
    throw "Virtual environment not found. Run .\build.ps1 once, or create .venv and install requirements.txt."
}
Start-Process -FilePath $python -ArgumentList (Join-Path $root "main.py") -WorkingDirectory $root

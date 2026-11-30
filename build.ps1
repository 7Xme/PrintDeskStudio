#requires -Version 5.1
<#
.SYNOPSIS
    Build PrintDeskStudio.exe (one-folder, windowed).

.DESCRIPTION
    Creates/uses .venv, installs requirements, runs the offline smoke test,
    regenerates the application icon and calls PyInstaller with the spec file.
    The one-folder layout avoids extracting ~250 MB on every launch, so the
    window appears in seconds instead of a minute.

.PARAMETER Clean
    Remove build/, dist/ and the PyInstaller cache before building.

.PARAMETER SkipTests
    Skip scripts\smoke_test.py (not recommended).

.EXAMPLE
    .\build.ps1
    .\build.ps1 -Clean
#>
[CmdletBinding()]
param(
    [switch]$Clean,
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

function Write-Step([string]$Text) {
    Write-Host ""
    Write-Host "==> $Text" -ForegroundColor Cyan
}

function Resolve-Python {
    $venvPython = Join-Path $root ".venv\Scripts\python.exe"
    if (Test-Path $venvPython) { return $venvPython }

    Write-Step "Creating virtual environment (.venv)"
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) {
        & py -3.13 -m venv .venv 2>$null
        if ($LASTEXITCODE -ne 0) { & py -3 -m venv .venv }
    } else {
        & python -m venv .venv
    }
    if (-not (Test-Path $venvPython)) {
        throw "Could not create .venv. Install Python 3.11+ (64-bit) and retry."
    }
    return $venvPython
}

$python = Resolve-Python
Write-Step "Python: $python"

Write-Step "Installing dependencies"
& $python -m pip install --upgrade pip | Out-Null
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed." }

if (-not $SkipTests) {
    Write-Step "Running offline smoke test"
    & $python scripts\smoke_test.py
    if ($LASTEXITCODE -ne 0) { throw "Smoke test failed; build aborted." }
}

Write-Step "Rendering application icon"
& $python scripts\make_icon.py
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed." }

# PyInstaller (and -Clean) deletes dist\PrintDeskStudio, so keep the user's
# portable images/ and topics/ libraries out of the way and restore them later.
$dist = Join-Path $root "dist\PrintDeskStudio"
$libraryNames = @("images", "topics")
$libraryBackup = Join-Path $root ".build_library_backup"
# An interrupted build may have left the user's libraries in the backup folder.
if (Test-Path $libraryBackup) {
    Write-Host "    restoring libraries from an interrupted build" -ForegroundColor DarkYellow
    New-Item -ItemType Directory -Force -Path $dist | Out-Null
    foreach ($name in $libraryNames) {
        $stale = Join-Path $libraryBackup $name
        if (Test-Path $stale) {
            Move-Item -Path $stale -Destination (Join-Path $dist $name) -Force
        }
    }
    Remove-Item -Path $libraryBackup -Recurse -Force -ErrorAction SilentlyContinue
}
if (Test-Path $dist) {
    New-Item -ItemType Directory -Force -Path $libraryBackup | Out-Null
    foreach ($name in $libraryNames) {
        $source = Join-Path $dist $name
        if (Test-Path $source) {
            Write-Host "    preserving $name\" -ForegroundColor DarkGray
            Move-Item -Path $source -Destination (Join-Path $libraryBackup $name) -Force
        }
    }
}

if ($Clean) {
    Write-Step "Cleaning previous build"
    foreach ($folder in @("build", "dist")) {
        if (Test-Path $folder) { Remove-Item -Recurse -Force $folder }
    }
    if (Test-Path "$env:LOCALAPPDATA\pyinstaller") {
        Remove-Item -Recurse -Force "$env:LOCALAPPDATA\pyinstaller" -ErrorAction SilentlyContinue
    }
}

Write-Step "Running PyInstaller"
& $python -m PyInstaller --noconfirm --clean PrintDeskStudio.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

foreach ($name in $libraryNames) {
    $backup = Join-Path $libraryBackup $name
    if (Test-Path $backup) {
        Move-Item -Path $backup -Destination (Join-Path $dist $name) -Force
    }
}
if (Test-Path $libraryBackup) {
    Remove-Item -Path $libraryBackup -Recurse -Force -ErrorAction SilentlyContinue
}

$exe = Join-Path $root "dist\PrintDeskStudio\PrintDeskStudio.exe"
if (-not (Test-Path $exe)) { throw "Build finished but $exe is missing." }

$folderMb = [math]::Round(((Get-ChildItem (Split-Path -Parent $exe) -Recurse -File | Measure-Object Length -Sum).Sum) / 1MB, 1)
Write-Host ""
Write-Host "Build complete: $exe" -ForegroundColor Green
Write-Host "Distribution folder: $(Split-Path -Parent $exe) ($folderMb MB total)" -ForegroundColor Green
Write-Host "Copy the whole PrintDeskStudio folder anywhere; keep the EXE next to _internal." -ForegroundColor Green
Write-Host "Saved images/topics live in the images\ and topics\ folders next to the EXE (kept across rebuilds)." -ForegroundColor Green
Write-Host "Settings/logs/temp stay in %LOCALAPPDATA%\PrintDeskStudio."

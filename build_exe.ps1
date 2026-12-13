# Builds dist\GigDiceTracker.exe (one file, no Python needed on the target PC).
# Run in PowerShell from the project folder:   powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
# PyInstaller goes into its own venv, so your normal Python stays untouched. The venv and the build files live in
# %LOCALAPPDATA%\GigDiceTracker-build (outside the project: OneDrive/Dropbox would lock them while syncing).
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location $root

$work = Join-Path $env:LOCALAPPDATA "GigDiceTracker-build"
$venv = Join-Path $work "venv"
$py = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "Creating build environment..."
    python -m venv $venv
    if ($LASTEXITCODE) { throw "python -m venv failed - is Python installed and on PATH?" }
}
& $py -m pip install --quiet --upgrade pip pyinstaller
if ($LASTEXITCODE) { throw "Installing PyInstaller failed." }

& $py -m PyInstaller --noconfirm --clean --onefile --console `
    --name GigDiceTracker `
    --add-data "$root\public;public" `
    --distpath "$root\dist" --workpath "$work\pyi" --specpath "$work" `
    "$root\app.py"
if ($LASTEXITCODE) { throw "PyInstaller failed." }

Write-Host ""
Write-Host "Done: $root\dist\GigDiceTracker.exe" -ForegroundColor Green

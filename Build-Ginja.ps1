[CmdletBinding()]
param(
    [string]$PythonExe = "C:\Ginja Development\.venv\Scripts\python.exe",
    [string]$AssetSource = (Join-Path $env:USERPROFILE "Desktop\Ginja Midi"),
    [switch]$UseExistingEnvironment,
    [switch]$AllowMissingArtwork
)
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
function Assert-Success([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit code $LASTEXITCODE)" }
}
if (-not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) {
    throw "Python not found. Supply -PythonExe with the full path to your Windows x64 python.exe."
}
if (-not (Test-Path -LiteralPath $AssetSource -PathType Container)) {
    throw "Artwork folder not found. Supply -AssetSource with your working Ginja Midi folder, or src\assets if already imported."
}
if ($UseExistingEnvironment) {
    $BuildPython = $PythonExe
    Write-Host "Using existing environment. It must already contain all runtime/build dependencies."
} else {
    $Venv = Join-Path $PSScriptRoot ".build-venv"
    if (-not (Test-Path -LiteralPath (Join-Path $Venv "Scripts\python.exe"))) {
        & $PythonExe -m venv $Venv
        Assert-Success "Create isolated build environment"
    }
    $BuildPython = Join-Path $Venv "Scripts\python.exe"
    & $BuildPython -m pip install -r requirements-build.txt
    Assert-Success "Install build dependencies"
}
$ArgsList = @("tools\build_windows.py", "--assets", $AssetSource)
if ($AllowMissingArtwork) { $ArgsList += "--allow-missing-artwork" }
& $BuildPython @ArgsList
Assert-Success "Build Ginja"
Write-Host "Build succeeded. Inspect release\ and test dist\Ginja\Ginja.exe before uploading."

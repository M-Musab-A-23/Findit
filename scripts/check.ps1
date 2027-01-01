param([switch]$Offline)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $repo
try {
    $python = Join-Path $repo '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Run scripts/setup.ps1 first.' }
    $offlineOnly = @()
    if ($Offline) { $offlineOnly += '--offline' }
    uv lock --check @offlineOnly --no-python-downloads --python $python
    if ($LASTEXITCODE -ne 0) { throw 'The dependency lock could not be checked.' }
    & $python -B -m pytest tests
    if ($LASTEXITCODE -ne 0) { throw 'Findit tests failed.' }
    if (Test-Path -LiteralPath (Join-Path $repo 'web/package-lock.json')) {
        npm.cmd --prefix web run check
        if ($LASTEXITCODE -ne 0) { throw 'Findit frontend type checks failed.' }
    }
} finally {
    Pop-Location
}

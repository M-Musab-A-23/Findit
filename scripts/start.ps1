param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $repo
try {
    $python = Join-Path $repo '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Run scripts/setup.ps1 first.' }
    $options = if ($NoBrowser) { @('--no-browser') } else { @() }
    & $python -B -m findit.launch @options
    if ($LASTEXITCODE -ne 0) { throw 'Findit failed to start.' }
} finally {
    Pop-Location
}

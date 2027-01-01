param([switch]$SkipWeb)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $repo
try {
    $python = Join-Path $repo '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Run scripts/setup.ps1 first.' }
    $release = Join-Path $repo 'release'
    $folder = Join-Path $release 'Findit'
    $program = Join-Path $folder 'Findit.exe'
    $running = Get-Process -Name 'Findit' -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $program }
    if ($running) { throw 'Findit.exe is running. Close it from its Settings page, then build again.' }
    if (Test-Path -LiteralPath (Join-Path $folder '.findit')) {
        throw 'release\Findit holds its own data folder, which a new build would delete. Move release\Findit\.findit somewhere safe first.'
    }

    # The first build downloads the packager from PyPI. Later builds use the local cache.
    uv sync --frozen --no-python-downloads --no-build --group parsers --group build --python $python
    if ($LASTEXITCODE -ne 0) { throw 'The build tools could not be installed.' }
    if (-not $SkipWeb) {
        npm.cmd --prefix web run build
        if ($LASTEXITCODE -ne 0) { throw 'The interface build failed.' }
    }
    & $python -B -m PyInstaller 'scripts\windows\findit.spec' --noconfirm --log-level WARN --distpath $release --workpath '.findit\build'
    if ($LASTEXITCODE -ne 0) { throw 'Packaging failed.' }

    # The shared copy keeps its data beside Findit.exe. It must never contain data from this computer.
    $archive = Join-Path $release 'Findit-windows.zip'
    if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive }
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    & $tar -a -c -f $archive -C $release 'Findit'
    if ($LASTEXITCODE -ne 0) { throw 'The zip file could not be made.' }

    # Inno Setup makes the installer. It is downloaded once and checked against a known fingerprint.
    $tools = Join-Path $repo '.findit\build\inno'
    $compiler = Join-Path $tools 'package\bin\ISCC.exe'
    if (-not (Test-Path -LiteralPath $compiler)) {
        New-Item -ItemType Directory -Force -Path $tools | Out-Null
        npm.cmd pack 'innosetup-compiler@6.3.1' --pack-destination $tools --silent
        $package = Join-Path $tools 'innosetup-compiler-6.3.1.tgz'
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $package)) { throw 'Inno Setup could not be downloaded.' }
        if ((Get-FileHash -LiteralPath $package -Algorithm SHA256).Hash -ne 'DDDD8F1F4EE10C65F88B41CEF5F9DD88454E5B23795126264B1B529E2305F0BC') {
            throw 'The downloaded Inno Setup is not the expected file.'
        }
        & $tar -x -z -f $package -C $tools
        if ($LASTEXITCODE -ne 0) { throw 'Inno Setup could not be unpacked.' }
    }
    & $compiler /Q 'scripts\windows\findit.iss'
    if ($LASTEXITCODE -ne 0) { throw 'The installer could not be made.' }
    $installer = Join-Path $release 'Findit-Setup.exe'

    # The copy on this computer uses the drawers and documents that were already read.
    [IO.File]::WriteAllText((Join-Path $folder 'data-folder.txt'), (Join-Path $repo '.findit'))
    $check = Start-Process -FilePath $program -ArgumentList '--check' -Wait -PassThru
    Get-Content -LiteralPath (Join-Path $repo '.findit\runs\app-check.json')
    if ($check.ExitCode -ne 0) { throw 'The packaged app did not pass its own check.' }
    Write-Host "Ready: $program"
    Write-Host "Installer: $installer"
    Write-Host "Zip without an installer: $archive"
} finally {
    Pop-Location
}

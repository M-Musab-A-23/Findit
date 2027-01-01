param([switch]$Offline)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $repo
try {
    $python = (py -3.12 -B -c "import sys; assert sys.version_info[:3] == (3, 12, 10); print(sys.executable)")
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.12.10 is required.' }
    $runtime = Join-Path $repo '.findit'
    & $python -B -c "from findit.config import load_settings; load_settings()"
    if ($LASTEXITCODE -ne 0) { throw 'Invalid Findit configuration or runtime path.' }
    if (-not (Test-Path -LiteralPath $runtime)) {
        New-Item -ItemType Directory -Path $runtime | Out-Null
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent().User
        $acl = [Security.AccessControl.DirectorySecurity]::new()
        $acl.SetOwner($identity)
        $acl.SetAccessRuleProtection($true, $false)
        $rule = [Security.AccessControl.FileSystemAccessRule]::new(
            $identity, 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow'
        )
        $acl.AddAccessRule($rule)
        Set-Acl -LiteralPath $runtime -AclObject $acl
    }
    & $python -B -c "from findit.config import load_settings; from findit.runtime import check_private_directory; check_private_directory(load_settings().runtime)"
    if ($LASTEXITCODE -ne 0) { throw 'Private runtime validation failed.' }
    # Packages come from the internet the first time. -Offline uses only what is already on this computer.
    $offlineOnly = @()
    if ($Offline) { $offlineOnly += '--offline' }
    uv sync --frozen @offlineOnly --no-python-downloads --no-build --group parsers --python $python
    if ($LASTEXITCODE -ne 0) { throw 'The Python packages could not be installed. See the error above.' }
    if (Test-Path -LiteralPath (Join-Path $repo 'web/package-lock.json')) {
        $web = Join-Path $repo 'web'
        $modules = Join-Path $web 'node_modules'
        foreach ($path in @($web,$modules)) {
            if ((Test-Path -LiteralPath $path) -and
                ((Get-Item -Force -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw 'The web runtime path must not redirect outside Findit.'
            }
        }
        $env:PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD = '1'
        npm.cmd --prefix $web ci @offlineOnly --ignore-scripts --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { throw 'The web packages could not be installed. See the error above.' }
        npm.cmd --prefix $web run build
        if ($LASTEXITCODE -ne 0) { throw 'The local frontend build failed.' }
    }
} finally {
    Pop-Location
}

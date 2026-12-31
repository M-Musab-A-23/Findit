"""Runtime directory protection and a Windows process lease."""

from contextlib import contextmanager
import os
from pathlib import Path
import stat
import subprocess

from findit.config import checked_path


_WINDOWS_PRIVACY = r"""
$ErrorActionPreference = 'Stop'
$path = $env:FINDIT_ACL_PATH
$current = [Security.Principal.WindowsIdentity]::GetCurrent().User
$acl = [IO.Directory]::GetAccessControl($path)
$rules = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
if ($acl.GetOwner([Security.Principal.SecurityIdentifier]) -ne $current -or
    -not $acl.AreAccessRulesProtected -or $rules.Count -ne 1 -or
    $rules[0].IdentityReference -ne $current -or
    $rules[0].AccessControlType -ne 'Allow' -or
    $rules[0].FileSystemRights -ne 'FullControl' -or
    $rules[0].InheritanceFlags -ne 'ContainerInherit, ObjectInherit' -or
    $rules[0].PropagationFlags -ne 'None') {
    exit 1
}
"""


# The same protection as scripts/setup.ps1, for a packaged app that has no setup step.
_WINDOWS_PREPARE = r"""
$ErrorActionPreference = 'Stop'
$path = $env:FINDIT_ACL_PATH
$current = [Security.Principal.WindowsIdentity]::GetCurrent().User
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetOwner($current)
$acl.SetAccessRuleProtection($true, $false)
$acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
    $current, 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow'))
[IO.Directory]::SetAccessControl($path, $acl)
"""


def _powershell(script: str, path: Path) -> bool:
    program = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    # PowerShell alone can take many seconds to start on a laptop that is short of memory.
    return subprocess.run(
        [str(program), "-NoProfile", "-NonInteractive", "-Command", script],
        env={**os.environ, "FINDIT_ACL_PATH": str(path)}, stdin=subprocess.DEVNULL, capture_output=True,
        timeout=60, check=False, creationflags=subprocess.CREATE_NO_WINDOW,
    ).returncode == 0


def prepare_private_directory(runtime: Path) -> None:
    """Create the data folder for the current user only. An existing folder is left as it is."""
    checked_path(runtime)
    if runtime.exists():
        return
    runtime.mkdir(mode=0o700)
    if os.name == "nt" and not _powershell(_WINDOWS_PREPARE, runtime):
        runtime.rmdir()
        raise RuntimeError("The data folder could not be made private")


def check_private_directory(runtime: Path) -> None:
    checked_path(runtime)
    if not runtime.is_dir():
        raise RuntimeError("Run scripts/setup.ps1 to prepare the private runtime directory")
    if os.name == "nt":
        if not _powershell(_WINDOWS_PRIVACY, runtime):
            raise RuntimeError("The runtime directory must grant access only to the current user")
    else:
        info = runtime.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise RuntimeError("The runtime directory requires owner-only permissions")


@contextmanager
def process_lease(runtime: Path):
    check_private_directory(runtime)
    path = runtime / "service.lock"
    try:
        info = path.lstat()
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise RuntimeError("Unsafe service lease file")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)

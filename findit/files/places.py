"""Find the main storage locations of this computer."""

from dataclasses import dataclass
from hashlib import blake2b
import os
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Place:
    id: str
    label: str
    path: str
    kind: str


KNOWN = (
    ("Desktop", "desktop", "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}"),
    ("Downloads", "downloads", "{374DE290-123F-4565-9164-39C4925E467B}"),
    ("Documents", "documents", "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}"),
    ("Pictures", "pictures", "{33E28130-4E1E-4676-835A-98395C3BC3BB}"),
)
FIXED_DRIVE = 3


def make(label: str, path, kind: str) -> Place:
    path = os.path.abspath(path)
    key = blake2b(os.path.normcase(path).encode("utf-8", "surrogatepass"), digest_size=8).hexdigest()
    return Place(key, label, path, kind)


def _known_folder(name: str, guid: str) -> Path | None:
    """Ask Windows, because Desktop and Documents often live inside OneDrive."""
    if os.name != "nt":
        return Path.home() / name
    import ctypes
    from uuid import UUID
    identifier = (ctypes.c_ubyte * 16).from_buffer_copy(UUID(guid).bytes_le)
    result = ctypes.c_wchar_p()
    locate = ctypes.windll.shell32.SHGetKnownFolderPath
    locate.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p)]
    locate.restype = ctypes.c_long
    try:
        return Path(result.value) if locate(identifier, 0, None, ctypes.byref(result)) == 0 else None
    finally:
        ctypes.windll.ole32.CoTaskMemFree(result)


def _drives() -> list[str]:
    if os.name != "nt":
        return []
    import ctypes
    return [root for root in os.listdrives() if ctypes.windll.kernel32.GetDriveTypeW(root) == FIXED_DRIVE]


def _onedrives() -> list[Path]:
    found = [Path(os.environ[name]) for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
             if os.environ.get(name)]
    try:
        found += sorted(entry for entry in Path.home().iterdir()
                        if entry.name == "OneDrive" or entry.name.startswith("OneDrive - "))
    except OSError:
        pass
    return found


def detect() -> list[Place]:
    found = [make(f"{root[0]} drive", root, "drive") for root in _drives()]
    for label, kind, guid in KNOWN:
        path = _known_folder(label, guid)
        if path is not None:
            found.append(make(label, path, kind))
    for path in _onedrives():
        _, _, account = path.name.partition(" - ")
        found.append(make(f"OneDrive ({account})" if account else "OneDrive", path, "onedrive"))
    unique = {}
    for place in found:
        if os.path.isdir(place.path):
            unique.setdefault(place.id, place)
    return list(unique.values())

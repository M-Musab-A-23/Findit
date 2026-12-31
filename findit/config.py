"""Strict, project-relative configuration for the local service."""

from dataclasses import dataclass
from pathlib import Path
import stat
import sys
import tomllib


# In the packaged app this is the folder of bundled files beside Findit.exe.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGED = bool(getattr(sys, "frozen", False))
DATA_POINTER = "data-folder.txt"


@dataclass(frozen=True, slots=True)
class Settings:
    runtime: Path
    import_files: int
    file_mib: int
    batch_mib: int
    parser_mib: int
    queue: int
    search_concurrency: int
    k1: float
    b: float
    candidates: int
    rrf_k: int

    host = "127.0.0.1"
    port = 8765
    schema = 1

    @property
    def authority(self) -> str:
        return f"{self.host}:{self.port}"

    @property
    def origin(self) -> str:
        return f"http://{self.authority}"


def checked_path(path: Path) -> Path:
    """Reject redirecting path components, including Windows junctions."""
    path = path.absolute()
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError:
            continue
        attributes = getattr(info, "st_file_attributes", 0)
        if stat.S_ISLNK(info.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Runtime path contains a redirecting component")
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError("Runtime path component is not a directory")
    return path


def _section(data: dict, name: str, keys: set[str]) -> dict:
    section = data.get(name)
    if not isinstance(section, dict) or section.keys() != keys:
        raise ValueError(f"Invalid keys in [{name}]")
    return section


def _integer(value: object, low: int, high: int, name: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer between {low} and {high}")
    return value


def _number(value: object, low: float, high: float, name: str) -> float:
    if type(value) not in (float, int) or not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return float(value)


def data_folder(project: Path) -> Path:
    """Keep data beside the project, or beside Findit.exe unless a pointer file names another folder."""
    if not PACKAGED or project != PROJECT_ROOT:
        return project / ".findit"
    home = Path(sys.executable).resolve().parent
    try:
        named = (home / DATA_POINTER).read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return home / ".findit"
    if not Path(named).is_absolute() or named.startswith(("\\\\", "//")):
        raise ValueError(f"{DATA_POINTER} must name a folder on this computer")
    return Path(named)


def load_settings(project: Path = PROJECT_ROOT) -> Settings:
    project = checked_path(project)
    with (project / "findit.toml").open("rb") as stream:
        data = tomllib.load(stream)
    if data.keys() != {"server", "storage", "limits", "retrieval", "models", "network"}:
        raise ValueError("Invalid configuration sections")
    server = _section(data, "server", {"host", "port", "workers"})
    if server["host"] != Settings.host or type(server["port"]) is not int or server["port"] != Settings.port:
        raise ValueError("Only 127.0.0.1:8765 is supported")
    _integer(server["workers"], 1, 1, "workers")
    storage = _section(data, "storage", {"root", "schema"})
    if storage["root"] != ".findit":
        raise ValueError("Storage must use the project-local .findit directory")
    _integer(storage["schema"], 1, 1, "schema")
    limits = _section(data, "limits", {"import_files", "file_mib", "batch_mib", "parser_mib", "queue", "search_concurrency"})
    maxima = {"import_files": 20, "file_mib": 10, "batch_mib": 40, "parser_mib": 384, "queue": 8, "search_concurrency": 2}
    validated = {key: _integer(limits[key], 1, maximum, key) for key, maximum in maxima.items()}
    if validated["batch_mib"] < validated["file_mib"]:
        raise ValueError("Batch size must be at least the per-file limit")
    retrieval = _section(data, "retrieval", {"k1", "b", "candidates", "rrf_k"})
    models = _section(data, "models", {"embed", "answer", "allow_download"})
    network = _section(data, "network", {"allow_fetch", "allow_cloud"})
    if models["embed"] != "off" or models["answer"] != "off" or models["allow_download"] is not False:
        raise ValueError("Model activation is unavailable")
    if any(value is not False for value in network.values()):
        raise ValueError("External network access is unavailable")
    return Settings(
        runtime=checked_path(data_folder(project)),
        **validated,
        k1=_number(retrieval["k1"], 0.0, 5.0, "k1"),
        b=_number(retrieval["b"], 0.0, 1.0, "b"),
        candidates=_integer(retrieval["candidates"], 1, 100, "candidates"),
        rrf_k=_integer(retrieval["rrf_k"], 1, 1000, "rrf_k"),
    )

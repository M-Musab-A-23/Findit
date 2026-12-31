from hashlib import sha256
import json
from pathlib import Path
import re
import stat

from findit.config import checked_path


HASH = re.compile("[0-9a-f]{64}")


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return sha256_stream(stream)


def sha256_stream(stream) -> str:
    import hashlib
    return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(directory: Path) -> dict:
    directory = checked_path(directory)
    manifest_path = directory / "manifest.json"
    for path in (manifest_path, directory / "index.sqlite3"):
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("Invalid generation file")
    if manifest_path.stat().st_size > 65536:
        raise ValueError("Invalid manifest size")
    manifest = json.loads(manifest_path.read_bytes())
    if not isinstance(manifest, dict) or manifest.get("schema") != 1:
        raise ValueError("Unsupported index schema")
    index = directory / "index.sqlite3"
    expected = manifest.get("files")
    if expected != [{"name": index.name, "bytes": index.stat().st_size, "sha256": file_digest(index)}]:
        raise ValueError("Index checksum mismatch")
    if not all(isinstance(manifest.get(k), str) and HASH.fullmatch(manifest[k])
               for k in ("build_key", "corpus_hash", "config_hash")):
        raise ValueError("Invalid generation hashes")
    return manifest

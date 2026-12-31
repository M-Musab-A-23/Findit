"""Bounded streaming intake into a checked, private staging root."""

from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
from uuid import uuid4

from findit.config import checked_path
from findit.security.paths import file_label


@dataclass(frozen=True, slots=True)
class StagedFile:
    name: str
    extension: str
    media_type: str
    key: str
    size: int
    sha256: str


class BlobStage:
    def __init__(self, root: Path, file_limit: int, batch_limit: int):
        self.root = checked_path(root)
        self.root.mkdir(mode=0o700, exist_ok=True)
        self.directory = self.root / uuid4().hex
        self.directory.mkdir(mode=0o700)
        self.file_limit = file_limit
        self.batch_limit = batch_limit
        self.files: list[StagedFile] = []
        self.total = 0

    def append(self, name: str, media_type: str, chunks) -> StagedFile:
        name, extension = file_label(name)
        key = uuid4().hex
        target = self.directory / key
        digest = sha256()
        size = 0
        try:
            with target.open("xb") as stream:
                for chunk in chunks:
                    size += len(chunk)
                    if size > self.file_limit or self.total + size > self.batch_limit:
                        raise ValueError("upload_limit")
                    digest.update(chunk)
                    stream.write(chunk)
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        file = StagedFile(name, extension, media_type, key, size, digest.hexdigest())
        self.total += size
        self.files.append(file)
        return file

    def discard(self) -> None:
        checked_path(self.directory)
        for file in self.files:
            (self.directory / file.key).unlink(missing_ok=True)
        self.directory.rmdir()

from hashlib import sha256
import json
from pathlib import Path


CORPUS_HASH = "33765bd0dd00ffb5b6753261bb164b0443c0bd84c41751781e4002162d60fa96"
QRELS_HASH = "6cbfdba7089dc819abc4d01440a356ffdfccdabab719b3f25efaeec81a8367ff"


def read_frozen(path: Path, expected: str):
    payload = path.read_bytes()
    if sha256(payload).hexdigest()!=expected:
        raise ValueError("Frozen fixture checksum mismatch")
    return [json.loads(line) for line in payload.splitlines() if line]


def verify_inputs(directory: Path):
    hashes = json.loads((directory/"sha256.json").read_bytes())
    for name,digest in hashes.items():
        if name.startswith("inputs/") and sha256((directory/name).read_bytes()).hexdigest()!=digest:
            raise ValueError("Frozen input checksum mismatch")

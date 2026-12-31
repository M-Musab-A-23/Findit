"""Immutable scoped little-endian vectors and exact cosine retrieval."""

from dataclasses import asdict
from hashlib import sha256
from heapq import nsmallest
import json
from math import fsum, isfinite, sqrt
import os
from pathlib import Path
from struct import Struct

from findit.config import checked_path
from findit.index.manifest import file_digest
from findit.models.ports import ModelInfo
from findit.store.catalog import canonical


def normalize(values, size: int) -> tuple[float, ...]:
    data = tuple(values)
    if len(data) != size or any(type(x) not in (int,float) or not isfinite(x) for x in data):
        raise ValueError("invalid_vector")
    length = sqrt(fsum(x*x for x in data))
    if not isfinite(length) or length <= 0:
        raise ValueError("invalid_vector")
    return tuple(x/length for x in data)


def write_vectors(directory: Path, cid: str, gid: str, model: ModelInfo, entries, *, fixture=False):
    if model.fixture != fixture or not 1 <= model.dimension <= 4096:
        raise ValueError("model_not_allowed")
    checked_path(directory)
    fmt = Struct("<" + "f" * model.dimension)
    mapping = {}
    with (directory / "vectors.f32").open("xb") as stream:
        for chunk_id, input_hash, values in entries:
            if chunk_id in mapping:
                raise ValueError("duplicate_vector_chunk")
            payload = fmt.pack(*normalize(values,model.dimension))
            mapping[chunk_id] = [len(mapping),input_hash,sha256(payload).hexdigest()]
            stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    manifest = {
        "schema":1,"cid":cid,"gid":gid,"model":asdict(model),"dtype":"f32le","normalization":"l2",
        "prefixes":["search_document: ","search_query: "],"rows":mapping,
        "sha256":file_digest(directory/"vectors.f32")
    }
    with (directory/"vector_manifest.json").open("xb") as stream:
        stream.write(canonical(manifest).encode())
        stream.flush()
        os.fsync(stream.fileno())


class VectorReader:
    def __init__(self, directory: Path, cid: str, gid: str, model: ModelInfo, *, fixture=False):
        self.path = checked_path(directory)/"vectors.f32"
        self.fmt = Struct("<"+"f"*model.dimension)
        manifest = json.loads((directory/"vector_manifest.json").read_bytes())
        if (model.fixture != fixture or manifest.get("schema")!=1 or manifest.get("model")!=asdict(model)
            or manifest.get("cid")!=cid or manifest.get("gid")!=gid
            or manifest.get("dtype")!="f32le" or manifest.get("normalization")!="l2"
            or manifest.get("prefixes")!=["search_document: ","search_query: "]):
            raise ValueError("model_mismatch")
        self.rows = manifest["rows"]
        if self.path.stat().st_size != len(self.rows)*self.fmt.size or file_digest(self.path)!=manifest["sha256"]:
            raise ValueError("vector_checksum_mismatch")
        if sorted(row[0] for row in self.rows.values()) != list(range(len(self.rows))):
            raise ValueError("invalid_vector_map")
        self.dimension = model.dimension

    def iter_scores(self, values, allowed: set[str]):
        query = normalize(values,self.dimension)
        def scores(stream):
            for cid,row in sorted(self.rows.items(),key=lambda item:item[1][0]):
                if cid not in allowed:
                    continue
                stream.seek(row[0]*self.fmt.size)
                payload = stream.read(self.fmt.size)
                if sha256(payload).hexdigest()!=row[2]:
                    raise ValueError("vector_checksum_mismatch")
                coordinates = self.fmt.unpack(payload)
                cosine = fsum(a*b for a,b in zip(query,coordinates,strict=True))
                yield cid,max(-1.,min(1.,cosine))
        with self.path.open("rb") as stream:
            yield from scores(stream)

    def query(self, values, allowed: set[str], k: int = 100) -> list[tuple[str,float]]:
        if not 1<=k<=100:
            raise ValueError("invalid_vector_budget")
        return nsmallest(k,self.iter_scores(values,allowed),key=lambda entry:(-entry[1],entry[0]))

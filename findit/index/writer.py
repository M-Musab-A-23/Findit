"""Build versioned SQLite postings from bounded sorted spill runs."""

from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from heapq import merge
from itertools import groupby
import json
import os
from pathlib import Path
import sqlite3
from struct import pack
from uuid import uuid4

from findit.config import checked_path
from findit.ingest.chunk import CHUNKER
from findit.index.manifest import file_digest, verify
from findit.search.tokens import TOKENIZER, tokenize
from findit.store.catalog import canonical


SPILL_BYTES = 32 * 1024 * 1024
FAN_IN = 16

SCHEMA = """
CREATE TABLE chunk(
 ordinal INTEGER PRIMARY KEY, did TEXT NOT NULL, version INTEGER NOT NULL, seq INTEGER NOT NULL,
 chunk_id TEXT NOT NULL UNIQUE, length INTEGER NOT NULL, title TEXT NOT NULL, source_label TEXT NOT NULL,
 format TEXT NOT NULL, published_at TEXT, language TEXT NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL,
 location TEXT NOT NULL
);
CREATE INDEX chunk_doc ON chunk(did,seq);
CREATE TABLE term(
 term_id INTEGER PRIMARY KEY, field TEXT NOT NULL, token TEXT NOT NULL,
 df INTEGER NOT NULL, cf INTEGER NOT NULL, UNIQUE(field,token)
);
CREATE TABLE posting(
 term_id INTEGER NOT NULL REFERENCES term(term_id), ordinal INTEGER NOT NULL REFERENCES chunk(ordinal),
 tf INTEGER NOT NULL, positions BLOB NOT NULL, PRIMARY KEY(term_id,ordinal)
) WITHOUT ROWID;
CREATE TABLE statistics(n INTEGER NOT NULL,total_length INTEGER NOT NULL);
"""


@dataclass(frozen=True, slots=True)
class IndexInput:
    did: str
    version: int
    seq: int
    chunk_id: str
    text: str
    title: str
    source_label: str
    format: str
    published_at: str | None
    language: str
    start: int
    end: int
    location: dict
    code: bool = False


def postings_for_chunk(item: IndexInput) -> tuple[int, dict[tuple[str, str], list[int]]]:
    terms = tokenize(item.text, item.code)
    positions: dict[tuple[str, str], list[int]] = defaultdict(list)
    for token in terms:
        positions["primary", token.term].append(token.position)
        if token.exact is not None:
            positions["exact", token.exact].append(token.position)
        for alias in token.aliases:
            positions["alias", alias].append(token.position)
    return len(terms), positions


def _sort_key(row):
    return row[0], row[1].encode("utf-8"), row[2]


def _write_run(path: Path, rows):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(canonical(row) + "\n")


def _read_run(path: Path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def _collapse_runs(directory: Path, runs: list[Path]) -> list[Path]:
    while len(runs) > FAN_IN:
        combined = []
        for start in range(0, len(runs), FAN_IN):
            batch = runs[start:start + FAN_IN]
            target = directory / f"{uuid4().hex}.run"
            _write_run(target, merge(*map(_read_run, batch), key=_sort_key))
            combined.append(target)
            for old in batch:
                old.unlink()
        runs = combined
    return runs


def _write_index(connection, directory: Path, inputs, spill_bytes: int):
    connection.executescript(SCHEMA)
    logical = sha256()
    rows, runs = [], []
    size = 0
    n = total_length = docs = 0
    previous = None
    previous_did = None

    def spill():
        path = directory / f"{uuid4().hex}.run"
        _write_run(path, sorted(rows, key=_sort_key))
        runs.append(path)
        rows.clear()

    for ordinal, item in enumerate(inputs, 1):
        order = (item.did, item.seq, item.chunk_id)
        if previous is not None and order <= previous:
            raise ValueError("Index input must be in strict document and chunk order")
        previous = order
        if item.did != previous_did:
            docs += 1
            previous_did = item.did
        length, positions = postings_for_chunk(item)
        metadata = (ordinal,item.did,item.version,item.seq,item.chunk_id,length,item.title,item.source_label,
                    item.format,item.published_at,item.language,item.start,item.end,canonical(item.location))
        connection.execute("INSERT INTO chunk VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", metadata)
        logical.update(canonical([metadata, item.code, sha256(item.text.encode()).hexdigest()]).encode() + b"\n")
        n += 1
        total_length += length
        for (field, token), occurrences in positions.items():
            estimate = 256 + len(token.encode("utf-8")) * 4 + len(occurrences) * 44
            if rows and size + estimate > spill_bytes:
                spill()
                size = 0
            rows.append((field, token, ordinal, occurrences))
            size += estimate
    if rows:
        spill()
    runs = _collapse_runs(directory, runs)
    merged = merge(*map(_read_run, runs), key=_sort_key)
    for term_id, ((field, token), group) in enumerate(groupby(merged, key=lambda row: (row[0], row[1])), 1):
        connection.execute("INSERT INTO term VALUES (?,?,?,?,?)", (term_id, field, token, 0, 0))
        df = cf = 0
        last = 0
        for _, _, ordinal, positions in group:
            if ordinal <= last or sorted(set(positions)) != positions:
                raise ValueError("Invalid posting order")
            last = ordinal
            tf = len(positions)
            connection.execute("INSERT INTO posting VALUES (?,?,?,?)",
                               (term_id, ordinal, tf, pack(f"<{tf}I", *positions)))
            df += 1
            cf += tf
        connection.execute("UPDATE term SET df=?,cf=? WHERE term_id=?", (df, cf, term_id))
    connection.execute("INSERT INTO statistics VALUES(?,?)", (n, total_length))
    for path in runs:
        path.unlink()
    return {"docs": docs, "chunks": n, "tokens": total_length}, logical.hexdigest()


def build_index(directory: Path, *, cid: str, gid: str, parent: str | None, inputs,
                config_hash: str, spill_bytes: int = SPILL_BYTES) -> dict:
    checked_path(directory.parent)
    directory.mkdir(mode=0o700)
    path = directory / "index.sqlite3"
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA journal_mode=DELETE")
        stats, corpus_hash = _write_index(connection, directory, inputs, spill_bytes)
        connection.commit()
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or connection.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Index integrity check failed")
    finally:
        connection.close()
    build_key = sha256(canonical([corpus_hash, config_hash, TOKENIZER, CHUNKER]).encode()).hexdigest()
    manifest = {
        "schema": 1, "cid": cid, "gid": gid, "parent": parent, "lexical": TOKENIZER,
        "chunker": CHUNKER, "parser": "blocks-1", "build_key": build_key,
        "scope_hash": sha256(canonical([cid]).encode()).hexdigest(),
        "corpus_hash": corpus_hash, "config_hash": config_hash, "embedding": None, "stats": stats,
        "files": [{"name": path.name, "bytes": path.stat().st_size, "sha256": file_digest(path)}],
    }
    with (directory / "manifest.json").open("xb") as stream:
        stream.write((canonical(manifest) + "\n").encode())
        stream.flush()
        os.fsync(stream.fileno())
    return verify(directory)

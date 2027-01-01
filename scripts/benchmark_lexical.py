"""Bounded P03 synthetic benchmark. Run from the project root with Python 3.12."""

from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from time import perf_counter_ns
from uuid import uuid4

from findit.config import load_settings
from findit.index.reader import Reader
from findit.index.writer import IndexInput, build_index
from findit.runtime import check_private_directory
from findit.search.lexical import rank
from findit.search.parse import parse_query


def documents():
    for number in range(1000):
        did = f"doc-{number:04d}"
        sentence = f"Field note {number}: plot {number % 29} received wind and sunlight at noon."
        yield IndexInput(did,1,0,did,sentence,did,did,"txt",None,"und",0,len(sentence),{})


def main():
    config = load_settings()
    check_private_directory(config.runtime)
    run = config.runtime / "runs" / "P03" / ("lexical-" + uuid4().hex[:12])
    run.mkdir(parents=True)
    target = run / str(uuid4())
    start = perf_counter_ns()
    manifest = build_index(target,cid="synthetic",gid=target.name,parent=None,inputs=documents(),
                           config_hash=sha256(b"benchmark-p03-v1").hexdigest())
    build_ms = (perf_counter_ns()-start)/1e6
    reader = Reader(target)
    queries = [parse_query(f"plot {number} \"wind and sunlight\"") for number in range(20)]
    for query in queries:
        rank([reader],query)
    samples = []
    for _ in range(10):
        for query in queries:
            start = perf_counter_ns()
            result = rank([reader], query)
            samples.append((perf_counter_ns()-start)/1e6)
            if not result or len(result)>100:
                raise RuntimeError("Unexpected bounded results")
    samples.sort()
    metrics = {
        "kind":"fixture","scenario":"serial BM25 over immutable SQLite with no result cache",
        "n": len(samples),"stats":manifest["stats"],"build_ms":round(build_ms,2),
        "index_bytes":manifest["files"][0]["bytes"],"build_key":manifest["build_key"],
        **{f"p{percentile}_ms":round(samples[ceil(percentile/100*len(samples))-1],3) for percentile in (50,95,99)},
    }
    (run/"lexical.json").write_text(json.dumps(metrics,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"evidence":str(run/"lexical.json"),**metrics}))


if __name__ == "__main__":
    main()

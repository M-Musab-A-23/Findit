"""Run E1 retrieval ablations once using fixed lexical settings."""

from ctypes import Structure, byref, c_ulonglong, c_uint32, windll
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from time import perf_counter_ns
from uuid import uuid4

from findit.config import PROJECT_ROOT,load_settings
from findit.eval.freeze import CORPUS_HASH,QRELS_HASH,read_frozen,verify_inputs
from findit.eval.report import summarize
from findit.index.generations import Generations
from findit.ingest.stage import stage_fixture
from findit.runtime import check_private_directory
from findit.search.lexical import Filters,rank
from findit.search.parse import parse_query
from findit.store.catalog import Catalog,canonical,stamp


FIXTURE = PROJECT_ROOT/"tests"/"fixtures"/"e1"


class MemoryStatus(Structure):
    _fields_ = [("length",c_uint32),("load",c_uint32),("total",c_ulonglong),("available",c_ulonglong),
                ("page_total",c_ulonglong),("page_available",c_ulonglong),("virtual",c_ulonglong),
                ("virtual_available",c_ulonglong),("extended",c_ulonglong)]


def available_bytes():
    status = MemoryStatus()
    from ctypes import sizeof
    status.length=sizeof(status)
    if not windll.kernel32.GlobalMemoryStatusEx(byref(status)):
        raise OSError("Cannot measure available memory")
    return status.available


def main():
    settings=load_settings()
    check_private_directory(settings.runtime)
    free=available_bytes()
    if free<1024**3:
        raise SystemExit("Less than 1 GiB available. E1 evaluation deferred.")
    verify_inputs(FIXTURE)
    rows=read_frozen(FIXTURE/"corpus.jsonl",CORPUS_HASH)
    questions=read_frozen(FIXTURE/"evaluation"/"qrels.jsonl",QRELS_HASH)
    query_inputs=[{key:question[key] for key in ("id","split","query","filters")} for question in questions]
    Random(1729).shuffle(query_inputs)
    folder=settings.runtime/"runs"/"P07"
    run=folder/("fixture-"+uuid4().hex[:12])
    run.mkdir(parents=True)
    local=replace(settings,runtime=run)
    catalog=Catalog(run/"catalog.sqlite3")
    catalog.initialize()
    gen=Generations(catalog,local)
    owners={split:catalog.create_collection("evaluator",split,["txt","md","html","csv","pdf","docx"])
            for split in ("dev","test")}
    start=perf_counter_ns()
    input_bytes=0
    for row in rows:
        payload=(FIXTURE/"inputs"/row["split"]/f"{row['id']}.{row['format']}").read_bytes()
        input_bytes+=len(payload)
        stage_fixture(catalog,run,"evaluator",owners[row["split"]],row["id"],row["format"],payload)
    parse_ms=(perf_counter_ns()-start)/1e6
    start=perf_counter_ns()
    active={split:gen.rebuild("evaluator",cid,fixtures=True) for split,cid in owners.items()}
    readers={split:gen.reader(cid,active[split]) for split,cid in owners.items()}
    build_ms=(perf_counter_ns()-start)/1e6
    raw={}
    for mode in ("tfidf","bm25"):
        raw[mode]={}
        for question in query_inputs:
            specs=question["filters"]
            scope=Filters(formats=tuple(specs.get("formats",[])),sources=tuple(specs.get("sources",[])))
            plan=parse_query(question["query"],bool(specs))
            reader=readers[question["split"]]
            start=perf_counter_ns()
            results=rank([reader],plan,scope,algorithm=mode,budget=10,k1=settings.k1,b=settings.b)
            raw[mode][question["id"]]={"ids":[hit.metadata["source_label"] for hit in results],
                                        "elapsed_ms":(perf_counter_ns()-start)/1e6}
    sealed=canonical(raw).encode()
    (run/"ranked.json").write_bytes(sealed+b"\n")
    test_questions=[item for item in questions if item["split"]=="test"]
    dev_questions=[item for item in questions if item["split"]=="dev"]
    blocked=[{"mode":label,"status":"blocked" if label in {"semantic_exact","hybrid","original"} else "deferred",
              "ndcg10":None,"p95_ms":None}
             for label in ("original","semantic_exact","hybrid","ann","reranker")]
    summaries={split:{"query_count":len(group),"rows":[summarize(raw,group,mode) for mode in raw]+blocked}
               for split,group in (("dev",dev_questions),("test",test_questions))}
    categories={category:{"query_count":sum(item["intent"]==category for item in test_questions),
                         "rows":[summarize(raw,test_questions,mode,category) for mode in raw]+blocked}
                for category in sorted({x["intent"] for x in test_questions})}
    summary={
        "schema":1,"kind":"fixture","run_id":"e1-v1","snapshot":CORPUS_HASH,"created_at":stamp(),
        "config_hash":sha256(canonical({"k1":settings.k1,"b":settings.b,"seed":1729,"top_k":10}).encode()).hexdigest(),
        "model":None,"gid":active["test"],"summary":summaries["test"],"categories":categories,
    }
    details={
        "summary":summary,"dev":summaries["dev"],"qrels_sha256":QRELS_HASH,
        "sealed_ranking_sha256":sha256(sealed).hexdigest(),"available_before_bytes":free,
        "input_bytes":input_bytes,"parse_and_stage_ms":round(parse_ms,3),"build_ms":round(build_ms,3),
        "collection_stats":{split:reader.manifest["stats"] for split,reader in readers.items()},
        "index_bytes":sum(reader.manifest["files"][0]["bytes"] for reader in readers.values()),
        "skip_reasons":{"original":"no aligned complete legacy replay","semantic_exact":"model memory floor",
                        "hybrid":"no compatible real embeddings","ann":"insufficient exact evidence",
                        "reranker":"no approved model or independent gain evidence"},
    }
    report=(json.dumps(details,indent=2)+"\n").encode()
    (run/"report.json").write_bytes(report)
    temporary=run/"e1-summary.json"
    temporary.write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    temporary.replace(folder/"e1-summary.json")
    print(json.dumps({"evidence":str(run/"report.json"), "test":summary["summary"], "build_ms":round(build_ms,3)}))


if __name__=="__main__":
    main()

"""Serve approved local evaluation summaries with no judgments or query text."""

import json

from fastapi import APIRouter, Request

from findit.api.errors import problem


router = APIRouter(prefix="/api/v1")


def _load(request):
    path = request.app.state.settings.runtime/"runs"/"P07"/"e1-summary.json"
    if not path.is_file() or path.stat().st_size>256*1024:
        return None
    report = json.loads(path.read_bytes())
    if report.get("kind") != "fixture" or report.get("run_id") != "e1-v1":
        return None
    return report


@router.get("/evaluations")
def evaluation_runs(request: Request, kind: str | None = None):
    report = _load(request)
    if report is None or (kind and report["kind"]!=kind):
        return {"items":[],"next_cursor":None}
    return {"items":[{key:report[key] for key in ("run_id","kind","snapshot","created_at")}], "next_cursor":None}


@router.get("/evaluations/{run_id}")
def evaluation_detail(request: Request, run_id: str, category: str | None = None):
    report = _load(request)
    if report is None or report["run_id"]!=run_id:
        return problem(request,404,"not_found","Benchmark unavailable.")
    if category is None:
        summary = report["summary"]
    else:
        summary = report["categories"].get(category)
        if summary is None:
            return problem(request,404,"not_found","Category unavailable.")
    return {key:report[key] for key in ("run_id","kind","snapshot","created_at","config_hash","model","gid")} | {
        "query_count":summary["query_count"],"category":category,"rows":summary["rows"],
    }

"""Drawers of this computer, and search by file name, contents and purpose."""

from typing import Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from findit.api.errors import problem
from findit.files.names import Unavailable


router = APIRouter(prefix="/api/v1")
Identity = Field(pattern=r"^\d{1,19}$")
MISSING = {
    "place": "This drawer is no longer available.",
    "folder": "That folder could not be found on this computer.",
    "file": "This file has moved or was deleted. Check the laptop again to update the list.",
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewPlace(Strict):
    path: str = Field(min_length=1, max_length=1000)


class Visibility(Strict):
    hidden: bool


class NameSearch(Strict):
    query: str = Field(min_length=1, max_length=200)
    place: str | None = Field(default=None, max_length=32)
    group: Literal["documents", "pictures", "video", "audio", "code", "archives"] | None = None
    modified_from: AwareDatetime | None = None
    offset: int = Field(default=0, ge=0, le=100_000)
    limit: int = Field(default=30, ge=1, le=100)


class Find(NameSearch):
    query: str = Field(min_length=1, max_length=400)
    look: Literal["all", "contents"] = "all"
    meaning: bool = False


class Choice(Strict):
    name: Literal["read", "meaning", "less_memory"]
    on: bool


class OpenFile(Strict):
    id: str = Identity
    how: Literal["open", "reveal"]


def _missing(request, error):
    return problem(request, 404, "not_found", MISSING.get(str(error), "Not found."))


def _index(request):
    return request.app.state.files


def _off(request):
    return problem(request, 503, "files_unavailable", "Searching this laptop is unavailable.")


@router.get("/places")
def places(request: Request):
    return _index(request).places() if _index(request) else _off(request)


@router.post("/places", status_code=202)
def add_place(request: Request, body: NewPlace):
    if not _index(request):
        return _off(request)
    try:
        return _index(request).add(body.path)
    except Unavailable as error:
        return _missing(request, error)


@router.post("/places/scan", status_code=202)
def scan(request: Request):
    if not _index(request):
        return _off(request)
    return {"started": _index(request).scan()}


@router.post("/places/{place}/visibility", status_code=204)
def visibility(request: Request, place: str, body: Visibility):
    if not _index(request):
        return _off(request)
    try:
        _index(request).hide(place, body.hidden)
    except Unavailable as error:
        return _missing(request, error)
    return Response(status_code=204)


@router.get("/places/{place}/entries")
def entries(request: Request, place: str, folder: str | None = Query(None, pattern=r"^\d{1,19}$"),
            offset: int = Query(0, ge=0, le=10_000_000), limit: int = Query(50, ge=1, le=100)):
    if not _index(request):
        return _off(request)
    try:
        return _index(request).entries(place, int(folder) if folder else None, offset, limit)
    except Unavailable as error:
        return _missing(request, error)


@router.get("/places/{place}/recent")
def recent(request: Request, place: str, limit: int = Query(8, ge=1, le=20)):
    return {"items": _index(request).recent(place, limit)} if _index(request) else _off(request)


@router.post("/files/search")
def search(request: Request, body: NameSearch):
    if not _index(request):
        return _off(request)
    return _index(request).search(body.query, place=body.place, group=body.group, modified_from=body.modified_from,
                                  offset=body.offset, limit=body.limit)


@router.post("/files/find")
def find(request: Request, body: Find):
    if not _index(request):
        return _off(request)
    return _index(request).find(body.query, look=body.look, meaning=body.meaning, place=body.place, group=body.group,
                                modified_from=body.modified_from, offset=body.offset, limit=body.limit)


@router.get("/files/progress")
def progress(request: Request):
    return _index(request).progress() if _index(request) else _off(request)


@router.post("/files/settings", status_code=204)
def choose(request: Request, body: Choice):
    if not _index(request):
        return _off(request)
    _index(request).choose(body.name, body.on)
    return Response(status_code=204)


@router.post("/files/open", status_code=204)
def open_file(request: Request, body: OpenFile):
    if not _index(request):
        return _off(request)
    try:
        _index(request).open(int(body.id), body.how == "reveal")
    except Unavailable as error:
        return _missing(request, error)
    except PermissionError:
        return problem(request, 403, "runnable_file", "Findit does not start programs. Show it in its folder instead.")
    except OSError:
        return problem(request, 502, "open_failed", "Windows could not open this file.")
    return Response(status_code=204)

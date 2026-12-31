"""Evidence endpoint with session-scoped cancellation."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from findit.api.errors import problem
from findit.search.service import SearchError


router = APIRouter(prefix="/api/v1")


class AnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid",strict=True)
    search_id: str = Field(min_length=1,max_length=100)
    style: Literal["brief"] = "brief"


@router.post("/answers")
async def answer(request: Request, data: AnswerRequest):
    service = request.app.state.answers
    if service is None:
        return problem(request,503,"evidence_unavailable","Search is unavailable.",True)
    supplied = request.headers.get("x-request-id")
    try:
        request_id = str(UUID(supplied)) if supplied else request.state.request_id
    except ValueError:
        return problem(request,422,"invalid_request_id","Use a UUID for cancellation.")
    request.state.request_id = request_id
    try:
        return await run_in_threadpool(service.answer,request.app.state.owner,request.state.session.id,
                                       request_id,data.search_id)
    except SearchError as error:
        return problem(request,error.status,error.code,"Evidence is unavailable. Refresh the search.",error.status>=500)


@router.post("/answers/{request_id}/cancel")
async def cancel(request: Request, request_id: UUID):
    service = request.app.state.answers
    if not service or not service.cancel(request.state.session.id,str(request_id)):
        return problem(request,409,"already_finished","This answer is no longer running.")
    return JSONResponse({"state":"cancelling"},status_code=202)

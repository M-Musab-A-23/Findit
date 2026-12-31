from fastapi import APIRouter, Request, Response

from findit.api.errors import problem
from findit.api.models import Bootstrap, LiveHealth, ReadyHealth, SessionGrant
from findit.security.session import COOKIE, SESSION_MAXIMUM, SESSION_SECONDS


router = APIRouter(prefix="/api/v1")


@router.get("/health/live", response_model=LiveHealth)
async def live():
    return LiveHealth()


@router.get("/health/ready", response_model=ReadyHealth)
def ready(request: Request):
    health = request.app.state.catalog_health()
    if health is None:
        return problem(request, 503, "index_unavailable", "The catalog is unavailable.", True)
    return health


@router.post("/session", response_model=SessionGrant)
async def exchange(bootstrap: Bootstrap, request: Request, response: Response):
    session = request.app.state.sessions.exchange(bootstrap.ticket)
    if session is None:
        return problem(request, 401, "invalid_ticket", "The launch ticket is invalid or expired.")
    response.set_cookie(COOKIE, session.id, httponly=True, samesite="strict",
                        max_age=SESSION_MAXIMUM, path="/api/v1")
    return SessionGrant(csrf=session.csrf, expires_in=SESSION_SECONDS)


@router.get("/session", response_model=SessionGrant)
async def current_session(request: Request):
    return SessionGrant(csrf=request.state.session.csrf,
                        expires_in=request.app.state.sessions.remaining(request.state.session))


@router.post("/quit", status_code=202)
def quit_findit(request: Request):
    """Close Findit. The packaged app has no window of its own to stop it from."""
    if request.app.state.stop is None:
        return problem(request, 503, "unavailable", "Findit can't be closed from here.")
    request.app.state.stop()
    return {"closing": True}


@router.delete("/session", status_code=204)
async def logout(request: Request):
    session = request.state.session
    request.app.state.sessions.invalidate(session)
    request.app.state.quotas.clear(session.id)
    if request.app.state.searcher is not None:
        request.app.state.searcher.traces.invalidate(session.id)
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/api/v1", httponly=True, samesite="strict")
    return response

from fastapi import Request
from fastapi.responses import JSONResponse


def problem(request: Request, status: int, code: str, message: str, retryable: bool = False):
    return JSONResponse(
        status_code=status,
        content={"error": {
            "code": code, "message": message, "retryable": retryable,
            "request_id": request.state.request_id,
        }},
    )

"""Report currently enabled model capabilities."""

from fastapi import APIRouter


router = APIRouter(prefix="/api/v1")


@router.get("/models")
async def model_status():
    off = {"state":"off","name":None,"weights_bytes":None}
    return {"embedding":off | {"dimension":None},"generator":off,"cloud":False,"fallback":"keyword"}

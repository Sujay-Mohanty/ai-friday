from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from app.models.api_models import ExplainRequest
from app.services.query_service import QueryService
import json

router = APIRouter()
_service = None

def get_service():
    global _service
    if _service is None:
        _service = QueryService()
    return _service


@router.post("/explain")
async def explain_query(request: ExplainRequest):
    async def event_generator():
        async for event in get_service().stream_query(request.query, request.context_id):
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )

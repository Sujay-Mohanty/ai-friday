from fastapi import APIRouter
from app.models.api_models import FeedbackRequest

router = APIRouter()
_feedback_store: list = []

@router.post("/feedback")
def submit_feedback(request: FeedbackRequest):
    _feedback_store.append(request.dict())
    return {"status": "received", "query_id": request.query_id}

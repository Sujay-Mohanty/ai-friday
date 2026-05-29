from fastapi import APIRouter, HTTPException
from app.models.api_models import QueryRequest, QueryResponse
from app.services.query_service import QueryService

router = APIRouter()
_service = None

def get_service():
    global _service
    if _service is None:
        _service = QueryService()
    return _service


@router.post("/query", response_model=QueryResponse)
async def process_query(request: QueryRequest):
    try:
        result = get_service().process_query(request.query)
        if not result['success']:
            raise HTTPException(status_code=400, detail=result.get('response'))
        return QueryResponse(**result)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime


class QueryRequest(BaseModel):
    query: str
    context_id: Optional[str] = None


class ConfidenceScore(BaseModel):
    score: float
    level: str
    should_retry: bool
    breakdown: Dict[str, float]


class SourceItem(BaseModel):
    index: int
    document: str
    page: str
    chunk: int
    score: float
    trust_tier: str
    text: str
    metadata: Dict[str, Any] = {}


class QueryResponse(BaseModel):
    success: bool
    query: str
    response: str
    confidence: ConfidenceScore
    agent: str
    routing: Dict[str, Any]
    attempts: int
    retry_history: List[Any] = []
    warning: Optional[str] = None
    query_id: str
    timestamp: datetime
    sources: List[SourceItem] = []
    tokens_used: int = 0
    co2_estimate: float = 0.0


class ExplainRequest(BaseModel):
    query: str
    context_id: Optional[str] = None


class FeedbackRequest(BaseModel):
    query_id: str
    rating: int
    helpful: bool
    comment: Optional[str] = None

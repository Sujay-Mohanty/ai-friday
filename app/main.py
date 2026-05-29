from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.query_api import router as query_router
from app.api.routes.explain import router as explain_router
from app.api.routes.stats_api import router as stats_router
from app.api.routes.health import router as health_router
from app.api.routes.feedback_api import router as feedback_router

app = FastAPI(
    title="Operations Intelligence Agent API",
    description="Enterprise Incident Resolution Copilot — Multi-Agent RAG",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(query_router, prefix="/api/v1", tags=["Query"])
app.include_router(explain_router, prefix="/api/v1", tags=["Explain"])
app.include_router(stats_router, prefix="/api/v1", tags=["Stats"])
app.include_router(health_router, prefix="/api/v1", tags=["Health"])
app.include_router(feedback_router, prefix="/api/v1", tags=["Feedback"])


@app.get("/")
def root():
    return {
        "service": "Operations Intelligence Agent",
        "version": "1.0.0",
        "endpoints": {
            "query": "/api/v1/query",
            "explain": "/api/v1/explain",
            "stats": "/api/v1/stats",
            "health": "/api/v1/health",
        },
    }

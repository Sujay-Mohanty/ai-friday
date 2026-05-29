from fastapi import APIRouter
import chromadb
from chromadb.config import Settings

router = APIRouter()


@router.get("/stats")
def get_stats():
    try:
        client = chromadb.PersistentClient(
            path="data/chroma_incidents",
            settings=Settings(anonymized_telemetry=False)
        )
        collection = client.get_collection("incident_tickets")
        count = collection.count()
        return {"total_tickets": count, "collection": "incident_tickets", "status": "ready"}
    except Exception as e:
        return {"total_tickets": 0, "collection": "incident_tickets", "status": "not_ingested", "error": str(e)}

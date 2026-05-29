import chromadb
from chromadb.config import Settings

_client = None

def get_chroma_client():
    global _client
    if _client is None:
        _client = chromadb.PersistentClient(
            path="data/chroma_incidents",
            settings=Settings(anonymized_telemetry=False)
        )
    return _client

def get_or_create_collection(name: str = "incident_tickets"):
    client = get_chroma_client()
    return client.get_or_create_collection(name)

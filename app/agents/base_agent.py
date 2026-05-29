from abc import ABC, abstractmethod
from typing import Dict, List
import chromadb
from chromadb.config import Settings

from app.core.llm import main_llm
from app.core.embeddings import embedding_model


class BaseAgent(ABC):
    def __init__(self, agent_name: str, system_prompt: str):
        self.agent_name = agent_name
        self.system_prompt = system_prompt
        self.llm = main_llm
        self.embedding_model = embedding_model
        self.chroma_client = chromadb.PersistentClient(
            path="data/chroma_incidents",
            settings=Settings(anonymized_telemetry=False)
        )
        try:
            self.collection = self.chroma_client.get_collection("incident_tickets")
        except Exception:
            self.collection = self.chroma_client.get_or_create_collection("incident_tickets")

    @abstractmethod
    def can_handle(self, query: str) -> float:
        pass

    def retrieve_context(self, query: str, n_results: int = 5, filters: Dict = None) -> List[Dict]:
        query_embedding = self.embedding_model.embed_query(query)
        kwargs = {"query_embeddings": [query_embedding], "n_results": n_results}
        if filters:
            kwargs["where"] = filters
        results = self.collection.query(**kwargs)
        contexts = []
        for i in range(len(results['documents'][0])):
            contexts.append({
                'text': results['documents'][0][i],
                'metadata': results['metadatas'][0][i],
                'distance': results['distances'][0][i] if 'distances' in results else None,
                'id': results['ids'][0][i] if 'ids' in results else None,
            })
        return contexts

    def generate_response(self, query: str, contexts: List[Dict], extra_instruction: str = "") -> str:
        context_text = "\n\n".join([
            f"[Ticket {i+1}] {ctx['text']}" for i, ctx in enumerate(contexts)
        ])
        prompt = f"""{self.system_prompt}
{extra_instruction}

Retrieved Incident Context:
{context_text}

User Query: {query}

Respond concisely and accurately based on the context above."""
        return self.llm.invoke(prompt).content

    def process(self, query: str) -> Dict:
        contexts = self.retrieve_context(query)
        response = self.generate_response(query, contexts)
        return {
            'agent': self.agent_name,
            'response': response,
            'contexts': contexts,
            'metadata': {'num_contexts': len(contexts)}
        }

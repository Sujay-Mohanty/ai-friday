"""
Central Embedding Configuration — single source of truth.
Toggle provider via PROVIDER= in .env ("tcs" or "groq").
NOTE: Switching providers requires rebuilding the ChromaDB vector store.
"""
from app.core.config import settings


def _build_embedding_model():
    if settings.PROVIDER == "groq":
        from langchain_huggingface import HuggingFaceEmbeddings
        return HuggingFaceEmbeddings(model_name=settings.GROQ_EMBED_MODEL)
    else:  # tcs
        import httpx
        import os
        from langchain_openai import OpenAIEmbeddings
        os.environ["TIKTOKEN_CACHE_DIR"] = "./token"
        client = httpx.Client(verify=False)
        return OpenAIEmbeddings(
            base_url=settings.BASE_URL,
            model=settings.TCS_EMBED_MODEL,
            api_key=settings.TCS_API_KEY,
            http_client=client,
            tiktoken_model_name="text-embedding-3-large",
        )


embedding_model = _build_embedding_model()

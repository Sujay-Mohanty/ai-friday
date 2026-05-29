"""
Central LLM Configuration — single source of truth.
Toggle provider via PROVIDER= in .env ("tcs" or "groq").
"""
from app.core.config import settings


def _build_llms():
    if settings.PROVIDER == "groq":
        from langchain_groq import ChatGroq
        main = ChatGroq(
            groq_api_key=settings.GROQ_API_KEY,
            model_name=settings.GROQ_MAIN_MODEL,
            temperature=0.2,
        )
        fast = ChatGroq(
            groq_api_key=settings.GROQ_API_KEY,
            model_name=settings.GROQ_FAST_MODEL,
            temperature=0.1,
        )
    else:  # tcs
        import httpx
        from langchain_openai import ChatOpenAI
        client = httpx.Client(verify=False)
        main = ChatOpenAI(
            base_url=settings.BASE_URL,
            model=settings.TCS_MAIN_MODEL,
            api_key=settings.TCS_API_KEY,
            http_client=client,
            temperature=0.2,
        )
        fast = ChatOpenAI(
            base_url=settings.BASE_URL,
            model=settings.TCS_FAST_MODEL,
            api_key=settings.TCS_API_KEY,
            http_client=client,
            temperature=0.1,
        )
    return main, fast


main_llm, fast_llm = _build_llms()

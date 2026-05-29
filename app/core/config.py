from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Provider toggle: "tcs" or "groq"
    PROVIDER: str = "tcs"

    # TCS GenAI credentials
    TCS_API_KEY: str = ""
    BASE_URL: str = "https://genailab.tcs.in"
    TCS_MAIN_MODEL: str = "azure_ai/genailab-maas-DeepSeek-V3-0324"
    TCS_FAST_MODEL: str = "azure/genailab-maas-gpt-4o-mini"
    TCS_EMBED_MODEL: str = "azure/genailab-maas-text-embedding-3-large"

    # Groq credentials
    GROQ_API_KEY: str = ""
    GROQ_MAIN_MODEL: str = "llama-3.3-70b-versatile"
    GROQ_FAST_MODEL: str = "llama-3.1-8b-instant"
    GROQ_EMBED_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"

    USE_MOCK: bool = True

    class Config:
        env_file = ".env"


settings = Settings()

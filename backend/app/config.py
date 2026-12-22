# Configuration module for FinTrade AI
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    DATABASE_URL: str
    PROJECT_NAME: str = "FinTrade AI"
    ENVIRONMENT: str = "development"

    # Gemini Config
    GEMINI_API_KEY: str = ""
    GEMINI_EMBEDDING_MODEL: str = "gemini-embedding-001"


    GEMINI_EMBEDDING_DIMENSION: int = 768

    # Qdrant Config
    QDRANT_PATH: str = "./qdrant_data"
    QDRANT_COLLECTION: str = "article_embeddings"

    # Deduplication / Clustering Config
    SEMANTIC_DUPLICATE_THRESHOLD: float = 0.92
    EVENT_SIMILARITY_THRESHOLD: float = 0.85
    EVENT_TEMPORAL_WINDOW_DAYS: int = 2

    # Marketaux Config
    MARKETAUX_API_KEY: str = "IEVCQ87isDj4MLxaYFOQVGiPFi6KvG5XBZMDybYy"

    # Additional News API Configs
    NEWSAPI_KEY: str = ""
    GNEWS_API_KEY: str = ""
    CURRENTS_API_KEY: str = ""
    MEDIASTACK_API_KEY: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()

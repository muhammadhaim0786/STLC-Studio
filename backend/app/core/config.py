"""Application settings. All secrets come from environment variables only."""
from pydantic_settings import BaseSettings

from .ai_config import env_file_path


class Settings(BaseSettings):
    database_url: str = "sqlite:///./stlc_studio.db"
    jwt_secret: str = "dev-only-change-me-in-env"  # overridden by JWT_SECRET in .env
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60 * 12
    # Legacy single-provider fields, kept for backward compatibility. The
    # live AI configuration (provider registry + failover chain) is managed
    # by app.core.ai_config and can be changed from the Settings screen.
    ai_provider: str = "template"
    ai_api_key: str = ""  # AI_API_KEY in .env, never hardcoded
    ai_model: str = ""
    # Any OpenAI-compatible endpoint: OpenAI, Groq, OpenRouter, Mistral,
    # SambaNova, Cohere compatibility API, NVIDIA NIM, local servers.
    ai_base_url: str = "https://api.openai.com/v1"
    cors_origins: str = "http://localhost:5173,http://localhost:8080"

    class Config:
        env_file = str(env_file_path())
        extra = "ignore"


settings = Settings()

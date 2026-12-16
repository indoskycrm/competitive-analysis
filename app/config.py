"""Runtime settings. Environment variable names match the fields in upper case."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    secret_key: str = "change-me-to-a-long-random-string"
    email_encryption_key: str = ""
    database_url: str = "sqlite:///./data/app.db"
    execution_mode: str = "inline"
    n8n_webhook_url: str = "http://localhost:5678/webhook/competitive-analysis"
    n8n_callback_url: str = "http://host.docker.internal:8000/webhooks/n8n/evidence"
    n8n_callback_secret: str = "dev-callback-secret"
    analysis_timeout_seconds: int = 300
    llm_provider: str = "mock"
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/oauth/gmail/callback"

    @property
    def llm_configured(self) -> bool:
        if self.llm_provider == "mock":
            return True
        return bool(self.llm_api_key.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()

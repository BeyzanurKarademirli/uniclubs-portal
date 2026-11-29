"""Uygulama ayarları: ortam değişkenlerinden (.env) okunur."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "development"
    secret_key: str = "dev-secret-change-me"
    database_url: str = "sqlite:///./uniclubs.db"
    allowed_origins: str = "http://localhost:5173"
    access_token_expire_minutes: int = 60
    groq_api_key: str = ""

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()

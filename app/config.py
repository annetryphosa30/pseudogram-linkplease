import os
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    PSEUDOGRAM_API_KEY: str = "dHJ5cGhfY2FuZGlkYXRlXzIwMjZAZXhhbXBsZS5jb20.4572068a5560adb8140b"
    PSEUDOGRAM_BASE_URL: str = "https://pseudogram-api.onrender.com"
    DATABASE_URL: str = "sqlite+aiosqlite:///./pseudogram.sqlite"
    MAX_RETRIES: int = 5
    PORT: int = 8000
    HOST: str = "0.0.0.0"
    WORKER_POLL_INTERVAL: float = 0.5
    WORKER_LEASE_TIMEOUT_SECONDS: int = 60
    RATE_LIMIT_REQUESTS: int = 10
    RATE_LIMIT_WINDOW_SECONDS: int = 60
    RECONCILIATION_INTERVAL_SECONDS: float = 2.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"
    log_level: str = "INFO"
    queue_backend: str = "memory"
    store_backend: str = "sqlite"
    sqlite_path: str = "./data/egm_mini_etl.db"
    redis_url: str = "redis://localhost:6379/0"
    max_retries: int = 3


def get_settings() -> Settings:
    return Settings()

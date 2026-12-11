from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"
    log_level: str = "INFO"
    queue_backend: str = "memory"
    store_backend: str = "sqlite"
    sqlite_path: str = "./data/egm_mini_etl.db"
    files_dir: str = "./data/files"  # archivio dei file del crawler (#45); su GCP è il bucket
    redis_url: str = "redis://localhost:6379/0"
    max_retries: int = 3

    # Run serializzate (ADR 0001). In locale: registro in memoria e task eseguiti subito.
    run_ledger_backend: str = "memory"  # memory | firestore
    task_queue_backend: str = "inline"  # inline | cloudtasks
    gcp_project_id: str = ""
    gcp_region: str = "europe-west1"
    tasks_invoker_sa: str = ""
    flows: str = "prezzi,comunicati,giornaliero"  # su GCP da infra/terraform/flussi.tf
    tasks_target_url: str = ""  # vuoto: si usa l'host della richiesta a /runs
    max_wait_minutes: int = 15
    lock_ttl_minutes: int = 25

    # Secret Manager su GCP, .env in locale (#13). SecretStr: stampandolo si vede solo "***".
    crawl4ai_api_key: SecretStr = SecretStr("")
    database_url: SecretStr = SecretStr("")  # vuoto: database in memoria


def get_settings() -> Settings:
    return Settings()

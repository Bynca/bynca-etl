from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"
    log_level: str = "INFO"
    files_dir: str = "./data/files"  # archivio dei file del crawler (#45); su GCP è il bucket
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
    gemini_api_key: SecretStr = SecretStr("")  # Gemini Decision (#64)

    # Copia del monitoraggio (ADR 0006): solo il job, mai le run. Su GCP tutto da Terraform.
    monitoraggio_database_url: SecretStr = SecretStr("")
    monitoraggio_cronistoria: str = ""  # vista del bucket di log cronistoria-run
    monitoraggio_flussi: dict[str, dict[str, str]] = {}  # da flussi.tf
    monitoraggio_costi: dict[str, str] = {}  # voce -> formula PromQL di costi.tf
    monitoraggio_misure: dict[str, str] = {}  # misura di stabilità -> PromQL orario
    monitoraggio_runbook: dict[str, str] = {}  # nome dell'alert -> sezione del runbook


def get_settings() -> Settings:
    return Settings()

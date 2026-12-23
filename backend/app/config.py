from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SECRET_KEY = "dev-only-change-me-8f2c1a6b4e7d9c0f3a5b7d9e1c2f4a6b"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "AI Production Planner"
    app_env: str = "development"
    secret_key: str = DEFAULT_SECRET_KEY
    access_token_expire_minutes: int = 720
    # Production bootstrap: demo users are never seeded when APP_ENV=production.
    # Demo orders/records can be seeded in production only when SEED_DEMO_DATA=true (showcase/demo deployments).
    admin_email: Optional[str] = None
    admin_password: Optional[str] = None
    seed_demo_data: bool = False
    data_dir: str = str(BASE_DIR / "data")
    database_url: Optional[str] = None
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173"

    # AI
    ai_provider: str = "local"
    openai_api_key: Optional[str] = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    anthropic_api_key: Optional[str] = None
    anthropic_model: str = "claude-3-5-sonnet-latest"

    # SAP
    sap_mode: str = "demo"
    sap_adapter: str = "odata"
    sap_odata_base_url: Optional[str] = None
    sap_client: str = "100"
    sap_username: Optional[str] = None
    sap_password: Optional[str] = None
    sap_verify_ssl: bool = True
    sap_orders_path: str = "/sap/opu/odata/sap/API_PRODUCTION_ORDER_2_SRV/A_ProductionOrder_2"
    sap_operations_path: str = "/sap/opu/odata/sap/API_PRODUCTION_ORDER_2_SRV/A_ProductionOrderOperation_2"
    sap_materials_path: Optional[str] = None
    sap_field_map: Optional[str] = None
    sap_order_write_map: Optional[str] = None
    sap_op_write_map: Optional[str] = None
    sap_ecc_middleware_url: Optional[str] = None
    sap_ecc_middleware_token: Optional[str] = None
    sap_gui_runner_url: Optional[str] = None
    sap_gui_runner_token: Optional[str] = None

    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir)
        if not p.is_absolute():
            p = (BASE_DIR / p).resolve()
        return p

    @property
    def upload_dir(self) -> Path:
        return self.data_path / "uploads"

    @property
    def report_dir(self) -> Path:
        return self.data_path / "reports"

    @property
    def workbook_dir(self) -> Path:
        return self.data_path / "workbooks"

    @property
    def database_uri(self) -> str:
        if self.database_url:
            url = self.database_url
            if url.startswith("postgres://"):
                url = url.replace("postgres://", "postgresql+psycopg2://", 1)
            return url
        return f"sqlite:///{self.data_path / 'planner.db'}"

    @property
    def is_sqlite(self) -> bool:
        return self.database_uri.startswith("sqlite")

    @property
    def cors_list(self) -> List[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]

    def ensure_dirs(self) -> None:
        for p in (self.data_path, self.upload_dir, self.report_dir, self.workbook_dir):
            p.mkdir(parents=True, exist_ok=True)

    @property
    def is_production(self) -> bool:
        return (self.app_env or "").strip().lower() == "production"

    @property
    def active_ai_provider(self) -> str:
        wanted = (self.ai_provider or "auto").lower()
        if wanted == "auto":
            if self.openai_api_key:
                return "openai"
            if self.anthropic_api_key:
                return "anthropic"
            return "local"
        if wanted == "openai" and not self.openai_api_key:
            return "local"
        if wanted == "anthropic" and not self.anthropic_api_key:
            return "local"
        if wanted not in {"local", "openai", "anthropic"}:
            return "local"
        return wanted


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

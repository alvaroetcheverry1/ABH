import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str = "postgresql://abe:abe_local_dev@localhost:5432/abe"
    monthly_cap_eur: float = 30.0
    abe_api_token: str = ""
    lemonsqueezy_webhook_secret: str = ""
    stripe_webhook_secret: str = ""
    cloudflare_pages_project: str = "abe-landings"

    @property
    def sqlalchemy_url(self) -> str:
        return self.database_url.replace("postgresql://", "postgresql+psycopg://", 1)


def load_env_file(path: Path = ROOT / ".env") -> None:
    """Exporta las claves de .env al entorno (litellm y el router las leen de os.environ).
    Las variables ya definidas en el entorno tienen prioridad."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if v.strip():
            os.environ.setdefault(k.strip(), v.strip())


load_env_file()
settings = Settings()

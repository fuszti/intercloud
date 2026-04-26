from pydantic_settings import BaseSettings
from pathlib import Path


class Settings(BaseSettings):
    # iCloud
    icloud_email: str
    icloud_password: str

    # Google Drive
    google_client_id: str
    google_client_secret: str
    google_refresh_token: str

    # Sync
    sync_interval_minutes: int = 15

    # App
    app_secret_key: str
    data_dir: Path = Path("/data")
    log_level: str = "INFO"

    @property
    def icloud_cookie_dir(self) -> Path:
        return self.data_dir / "icloud_session"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "intercloud.db"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()

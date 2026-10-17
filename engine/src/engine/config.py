from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """All paths live under one data directory so the whole engine can be
    pointed at a different location (e.g. for tests) by setting one env var.
    """

    data_dir: Path = Path("data")
    duckdb_path: Path | None = None
    holiday_cache_path: Path | None = None
    first_sync_years_back: int = 10

    def model_post_init(self, __context) -> None:
        if self.duckdb_path is None:
            self.duckdb_path = self.data_dir / "market.duckdb"
        if self.holiday_cache_path is None:
            self.holiday_cache_path = self.data_dir / "nse_holidays_cache.json"

    class Config:
        env_prefix = "ENGINE_"


settings = Settings()

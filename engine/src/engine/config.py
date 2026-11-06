from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """All paths live under one data directory so the whole engine can be
    pointed at a different location (e.g. for tests) by setting one env var.
    """

    data_dir: Path = Path("data")
    duckdb_path: Path | None = None
    holiday_cache_path: Path | None = None
    chroma_path: Path | None = None
    first_sync_years_back: int = 10
    # Announcements are fetched market-wide, a week per request; ten years
    # of them is not a sensible first sync, so only recent ones are kept.
    announcements_days_back: int = 90
    # How long one sync may spend asking Yahoo for annual figures. The first
    # sync covers the most-traded stocks and later ones carry on; the
    # backfill command (python -m engine.backfill) has no limit.
    annual_fetch_max_seconds: int = 600
    # The write-up model cites with short ids ([m7]) that code expands again. Set
    # ENGINE_SHORT_CITATION_IDS=false to give it the full ids, as before.
    short_citation_ids: bool = True

    def model_post_init(self, __context) -> None:
        if self.duckdb_path is None:
            self.duckdb_path = self.data_dir / "market.duckdb"
        if self.chroma_path is None:
            self.chroma_path = self.data_dir / "chroma"
        if self.holiday_cache_path is None:
            self.holiday_cache_path = self.data_dir / "nse_holidays_cache.json"

    class Config:
        env_prefix = "ENGINE_"


settings = Settings()

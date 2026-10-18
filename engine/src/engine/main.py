from __future__ import annotations

from datetime import date

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import db
from .announcements import EvidenceStore, NSEAnnouncementFetcher
from .config import settings
from .holidays import HolidayCalendar
from .research_prep import prepare_research
from .sectors import NSESectorFetcher
from .sync import SyncStopped, sync_market_data

app = FastAPI(title="SwingStocksLens engine")


@app.get("/engine/health")
def health():
    return {"status": "ok"}


@app.post("/engine/sync")
def sync():
    con = db.connect(settings.duckdb_path, read_only=False)
    calendar = HolidayCalendar(settings.holiday_cache_path)
    try:
        summary = sync_market_data(
            con,
            calendar,
            first_sync_years_back=settings.first_sync_years_back,
            sector_fetcher=NSESectorFetcher(),
            announcement_fetcher=NSEAnnouncementFetcher(),
            evidence_store=EvidenceStore(settings.chroma_path),
            announcements_days_back=settings.announcements_days_back,
        )
        return {"ok": True, "message": summary.as_message()}
    except SyncStopped as e:
        return {"ok": False, "message": str(e)}
    finally:
        con.close()


class PrepareRequest(BaseModel):
    mode: str  # "swing" or "recovery"
    # symbol -> how many of the mode's queries it passed
    queries_passed: dict[str, int]
    as_of: date | None = None  # defaults to the latest synced date


@app.post("/engine/prepare")
def prepare(request: PrepareRequest):
    """Numbers, signals, evidence and sector themes for a shortlist."""
    if request.mode not in ("swing", "recovery"):
        raise HTTPException(status_code=422, detail="mode must be 'swing' or 'recovery'")
    # Read-only: per the HLD this step only reads DuckDB, so it can run
    # while Spring Boot also has the file open read-only.
    con = db.connect(settings.duckdb_path, read_only=True)
    try:
        as_of = request.as_of or db.get_last_fetched_date(con)
        if as_of is None:
            raise HTTPException(status_code=409, detail="No market data yet. Run Sync Market Data first.")
        return prepare_research(con, EvidenceStore(settings.chroma_path), request.mode, as_of, request.queries_passed)
    finally:
        con.close()

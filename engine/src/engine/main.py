from __future__ import annotations

from fastapi import FastAPI

from . import db
from .config import settings
from .holidays import HolidayCalendar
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
        summary = sync_market_data(con, calendar, first_sync_years_back=settings.first_sync_years_back)
        return {"ok": True, "message": summary.as_message()}
    except SyncStopped as e:
        return {"ok": False, "message": str(e)}
    finally:
        con.close()

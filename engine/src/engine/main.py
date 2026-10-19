from __future__ import annotations

import json
import queue
import threading
from contextlib import asynccontextmanager
from datetime import date

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import db
from .announcements import EvidenceStore, NSEAnnouncementFetcher
from .config import settings
from .holidays import HolidayCalendar
from .llm import ConfigError, RoutedLLM, get_router, health as llm_health
from .pipeline import run_research
from .research_prep import prepare_research
from .sectors import NSESectorFetcher
from .sync import SyncStopped, sync_market_data

# Provider API keys live in engine/.env (never committed), not in code.
load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Fail fast on a bad config/llm.yaml, and log which providers are usable.
    try:
        get_router()
    except ConfigError as e:
        raise SystemExit(f"Engine not started: {e}") from None
    yield


app = FastAPI(title="SwingStocksLens engine", lifespan=lifespan)


@app.get("/engine/health")
def health():
    return {"status": "ok", **llm_health()}  # + mode and each provider's state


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


@app.post("/engine/research")
def research(request: PrepareRequest):
    """Runs the research pipeline (N1-N4) for a shortlist and streams
    progress as server-sent events: pick_start / text / pick_restart /
    pick_declined, then one final `done` event carrying the full result
    (or `error`). Read-only on DuckDB."""
    if request.mode not in ("swing", "recovery"):
        raise HTTPException(status_code=422, detail="mode must be 'swing' or 'recovery'")
    events: queue.Queue = queue.Queue()

    def work():
        try:
            con = db.connect(settings.duckdb_path, read_only=True)
            try:
                as_of = request.as_of or db.get_last_fetched_date(con)
                if as_of is None:
                    raise RuntimeError("No market data yet. Run Sync Market Data first.")
                result = run_research(
                    con, EvidenceStore(settings.chroma_path), RoutedLLM(get_router()), request.mode, as_of,
                    request.queries_passed, emit=events.put,
                )
            finally:
                con.close()
            events.put({"event": "done", "result": result})
        except Exception as e:  # reported to the caller as an event, not a dropped connection
            events.put({"event": "error", "message": f"{type(e).__name__}: {e}"})
        finally:
            events.put(None)

    threading.Thread(target=work, daemon=True).start()

    def stream():
        while (event := events.get()) is not None:
            yield "data: " + json.dumps(event, default=str) + "\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")

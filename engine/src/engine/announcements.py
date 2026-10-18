from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

# Only the one-or-two-sentence summary NSE puts alongside each filing is
# stored -- not the attached PDF. PDF text extraction (PyMuPDF, per the
# Plan) is a later step; the summary is enough to say *what* was announced.
CHUNK_CHARS = 500
FETCH_WINDOW_DAYS = 7
UPSERT_BATCH = 2000


@dataclass(frozen=True)
class AnnouncementRecord:
    seq_id: str
    symbol: str
    date: date
    desc: str  # NSE's category, e.g. "Financial Results", "Bagging/Receiving of orders/contracts"
    text: str
    url: str | None


class AnnouncementFetcher(Protocol):
    def fetch(self, from_date: date, to_date: date) -> list[AnnouncementRecord]: ...


class NSEAnnouncementFetcher:
    def fetch(self, from_date: date, to_date: date) -> list[AnnouncementRecord]:
        from jugaad_data.nse import NSELive

        live = NSELive()
        records: list[AnnouncementRecord] = []
        window_start = from_date
        # Whole days only, in week-sized requests, so a day is never half
        # fetched (chunk ids below depend on seeing a symbol's full day).
        while window_start <= to_date:
            window_end = min(window_start + timedelta(days=FETCH_WINDOW_DAYS - 1), to_date)
            rows = live.corporate_announcements(segment="equities", from_date=window_start, to_date=window_end)
            for row in rows:
                try:
                    day = datetime.strptime(row["an_dt"].split()[0], "%d-%b-%Y").date()
                except (KeyError, ValueError, AttributeError):
                    continue
                if not row.get("symbol") or not row.get("attchmntText"):
                    continue
                records.append(AnnouncementRecord(
                    seq_id=str(row.get("seq_id")),
                    symbol=row["symbol"],
                    date=day,
                    desc=row.get("desc") or "",
                    text=row["attchmntText"].strip(),
                    url=row.get("attchmntFile"),
                ))
            window_start = window_end + timedelta(days=1)
        return records


def chunk_text(text: str, max_chars: int = CHUNK_CHARS) -> list[str]:
    """Split on sentence ends into pieces of at most `max_chars` (a single
    over-long sentence is kept whole rather than cut mid-word)."""
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    chunks, current = [], ""
    for s in sentences:
        if current and len(current) + 1 + len(s) > max_chars:
            chunks.append(current)
            current = s
        else:
            current = f"{current} {s}".strip()
    if current:
        chunks.append(current)
    return chunks


def evidence_id(symbol: str, day: date, n: int) -> str:
    """The HLD's id for a text chunk, e.g. E:TATAMOTORS:2026-10-03:1."""
    return f"E:{symbol}:{day.isoformat()}:{n}"


def to_chunks(records: list[AnnouncementRecord]) -> list[tuple[str, str, dict]]:
    """(id, text, metadata) per chunk. Numbering runs 1..n per symbol per
    day in NSE's own sequence order, so re-ingesting the same day gives
    the same ids (an upsert, not a duplicate)."""
    chunks = []
    counters: dict[tuple[str, date], int] = {}
    for r in sorted(records, key=lambda r: (r.symbol, r.date, int(r.seq_id) if r.seq_id.isdigit() else 0)):
        for piece in chunk_text(r.text):
            key = (r.symbol, r.date)
            counters[key] = counters.get(key, 0) + 1
            chunks.append((
                evidence_id(r.symbol, r.date, counters[key]),
                piece,
                {"symbol": r.symbol, "date": r.date.isoformat(), "type": r.desc, "source": r.url or ""},
            ))
    return chunks


class EvidenceStore:
    """ChromaDB `evidence` collection. `embedding_function` is injectable
    so tests don't download the embedding model; by default Chroma's own
    (all-MiniLM-L6-v2 via ONNX -- the model the Plan names, without
    pulling in PyTorch)."""

    def __init__(self, path, embedding_function=None):
        import chromadb

        client = chromadb.PersistentClient(path=str(path))
        kwargs = {"embedding_function": embedding_function} if embedding_function else {}
        self.collection = client.get_or_create_collection("evidence", **kwargs)

    def add(self, records: list[AnnouncementRecord]) -> int:
        chunks = to_chunks(records)
        # Chroma rejects a single call above its max batch size (~5.4k).
        for i in range(0, len(chunks), UPSERT_BATCH):
            batch = chunks[i : i + UPSERT_BATCH]
            self.collection.upsert(
                ids=[c[0] for c in batch],
                documents=[c[1] for c in batch],
                metadatas=[c[2] for c in batch],
            )
        return len(chunks)

    def latest(self, symbol: str, limit: int = 5, as_of: date | None = None) -> list[dict]:
        """Newest chunks for a symbol (newest first), optionally only those
        dated on/before `as_of`."""
        got = self.collection.get(where={"symbol": symbol})
        items = [
            {"id": i, "text": d, **m}
            for i, d, m in zip(got["ids"], got["documents"], got["metadatas"])
            if as_of is None or m["date"] <= as_of.isoformat()
        ]
        items.sort(key=lambda x: (x["date"], x["id"]), reverse=True)
        return items[:limit]

    def search(self, symbol: str, query: str, limit: int = 5) -> list[dict]:
        """Chunks for a symbol most similar in meaning to `query`."""
        got = self.collection.query(query_texts=[query], n_results=limit, where={"symbol": symbol})
        return [
            {"id": i, "text": d, **m}
            for i, d, m in zip(got["ids"][0], got["documents"][0], got["metadatas"][0])
        ]


def sync_announcements(store: EvidenceStore, fetcher: AnnouncementFetcher, from_date: date, to_date: date) -> int:
    return store.add(fetcher.fetch(from_date, to_date))

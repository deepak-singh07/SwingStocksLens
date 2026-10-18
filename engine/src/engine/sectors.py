from __future__ import annotations

from typing import Protocol

import duckdb

# NSE's sector indices. Their constituent lists are the only free,
# structured stock->sector mapping found; it covers a few hundred of the
# ~2,700 listed stocks (the larger ones), not all of them. Stocks outside
# every list keep sector = NULL and simply can't be grouped into a theme.
SECTOR_INDICES = {
    "NIFTY AUTO": "Auto",
    "NIFTY BANK": "Banks",
    "NIFTY FINANCIAL SERVICES": "Financial Services",
    "NIFTY FMCG": "FMCG",
    "NIFTY IT": "IT",
    "NIFTY MEDIA": "Media",
    "NIFTY METAL": "Metals",
    "NIFTY PHARMA": "Pharma",
    "NIFTY PSU BANK": "PSU Banks",
    "NIFTY REALTY": "Realty",
    "NIFTY HEALTHCARE INDEX": "Healthcare",
    "NIFTY CONSUMER DURABLES": "Consumer Durables",
    "NIFTY OIL & GAS": "Oil & Gas",
}


class SectorFetcher(Protocol):
    def fetch(self) -> dict[str, str]:
        """symbol -> sector name."""
        ...


class NSESectorFetcher:
    def fetch(self) -> dict[str, str]:
        from jugaad_data.nse import NSELive

        live = NSELive()
        mapping: dict[str, str] = {}
        for index_name, sector in SECTOR_INDICES.items():
            for row in live.live_index(index_name)["data"]:
                symbol = row.get("symbol")
                # The first row is the index itself (its symbol is the index
                # name); real constituents carry an EQN identifier.
                if symbol and symbol != index_name and "EQN" in (row.get("identifier") or ""):
                    # A stock in two lists (e.g. a bank in both Banks and
                    # Financial Services) keeps whichever is listed first above.
                    mapping.setdefault(symbol, sector)
        return mapping


def save_sectors(con: duckdb.DuckDBPyConnection, mapping: dict[str, str]) -> int:
    con.executemany(
        "UPDATE stocks SET sector = ? WHERE symbol = ?",
        [[sector, symbol] for symbol, sector in mapping.items()],
    )
    return con.execute("SELECT count(*) FROM stocks WHERE sector IS NOT NULL").fetchone()[0]

from __future__ import annotations

from datetime import date

import duckdb

from .announcements import EvidenceStore
from .cases import CaseStore
from .features import compute_features, feature_id, find_move_start
from .graph import Announcement, build_graph, events_near_move_start, peer_events, sector_themes
from .signals import evaluate_signals

EVIDENCE_PER_STOCK = 5


def prepare_research(
    con: duckdb.DuckDBPyConnection,
    store: EvidenceStore,
    mode: str,
    as_of: date,
    queries_passed: dict[str, int],
    case_store: CaseStore | None = None,
) -> dict:
    """Phase 4's whole job for one run (the HLD's Steps A, B, C and E):
    for each shortlisted symbol, the named numbers, the signals that fired,
    its latest announcement chunks, and graph-derived context; plus the
    sector themes across the whole shortlist. Read-only on DuckDB.

    `queries_passed` maps each shortlisted symbol to how many of the mode's
    queries it passed (what MULTI_QUERY_HIT needs).
    """
    symbols = sorted(queries_passed)
    features = compute_features(con, symbols, as_of)

    info = {
        symbol: {"sector": sector, "group": None}  # no free business-group source yet
        for symbol, sector in con.execute(
            f"SELECT symbol, sector FROM stocks WHERE symbol IN ({','.join('?' * len(symbols))})",
            symbols,
        ).fetchall()
    } if symbols else {}
    evidence = {s: store.latest(s, EVIDENCE_PER_STOCK, as_of) for s in symbols}

    # Peers' announcements need to be in the graph too, so pull each
    # sector peer (not only shortlisted stocks) into it.
    sectors = {i["sector"] for i in info.values() if i["sector"]}
    if sectors:
        placeholders = ",".join("?" * len(sectors))
        for peer, sector in con.execute(
            f"SELECT symbol, sector FROM stocks WHERE sector IN ({placeholders})", list(sectors)
        ).fetchall():
            info.setdefault(peer, {"sector": sector, "group": None})
    announcements = [
        Announcement(e["id"], e["symbol"], date.fromisoformat(e["date"]), e["type"])
        for s in info
        for e in (evidence[s] if s in evidence else store.latest(s, EVIDENCE_PER_STOCK, as_of))
    ]
    graph = build_graph(info, announcements)

    stocks = {}
    for symbol in symbols:
        f = features[symbol]
        closes = con.execute(
            "SELECT date, close FROM daily_prices WHERE symbol = ? AND date <= ? ORDER BY date", [symbol, as_of]
        ).fetchall()
        move_start = find_move_start([r[0] for r in closes], [r[1] for r in closes])
        stocks[symbol] = {
            "sector": info.get(symbol, {}).get("sector"),
            "features": {name: value for name, value in f.items()},
            "feature_ids": {name: feature_id(symbol, name) for name, value in f.items() if value is not None},
            "signals": evaluate_signals(f, mode, queries_passed[symbol]),
            "evidence": evidence[symbol],
            "peer_events": peer_events(graph, symbol, as_of),
            "events_near_move_start": events_near_move_start(graph, symbol, move_start),
            "move_start": move_start.isoformat() if move_start else None,
        }
        # The HLD's Step E: the 5 most similar past picks and how they ended.
        stocks[symbol]["similar_cases"] = (
            case_store.similar(mode, info.get(symbol, {}).get("sector"), stocks[symbol]["signals"]) if case_store else []
        )
    return {
        "as_of": as_of.isoformat(),
        "mode": mode,
        "stocks": stocks,
        "themes": sector_themes(graph, symbols),
    }

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import networkx as nx

# Announcement types that count as good news about a peer / a reason a
# stock might have started moving. NSE's own `desc` text is matched by
# keyword; the list is deliberately short and explicit.
POSITIVE_EVENT_KEYWORDS = ("order", "contract", "financial result", "outcome of board meeting", "acquisition", "dividend")


@dataclass(frozen=True)
class Announcement:
    id: str  # evidence id, e.g. E:TATAMOTORS:2026-10-03:1
    symbol: str
    date: date
    type: str


def build_graph(
    stocks: dict[str, dict],
    announcements: list[Announcement],
) -> nx.Graph:
    """Built fresh for one run (the HLD's Step C). `stocks` maps symbol ->
    {"sector": str|None, "group": str|None}. Nodes carry a `kind`
    attribute; edges carry a `relation`.

    Stocks with no sector (or group) just have no edge of that kind --
    they're left out of themes rather than guessed into one.
    """
    g = nx.Graph()
    for symbol, info in stocks.items():
        g.add_node(("stock", symbol), kind="stock", symbol=symbol)
        if info.get("sector"):
            g.add_node(("sector", info["sector"]), kind="sector", name=info["sector"])
            g.add_edge(("stock", symbol), ("sector", info["sector"]), relation="belongs_to")
        if info.get("group"):
            g.add_node(("group", info["group"]), kind="group", name=info["group"])
            g.add_edge(("stock", symbol), ("group", info["group"]), relation="part_of")

    # Peers: stocks in the same sector.
    by_sector: dict[str, list[str]] = {}
    for symbol, info in stocks.items():
        if info.get("sector"):
            by_sector.setdefault(info["sector"], []).append(symbol)
    for members in by_sector.values():
        for i, a in enumerate(members):
            for b in members[i + 1 :]:
                g.add_edge(("stock", a), ("stock", b), relation="peer_of")

    for ann in announcements:
        if ("stock", ann.symbol) not in g:
            continue
        node = ("announcement", ann.id)
        g.add_node(node, kind="announcement", date=ann.date, type=ann.type, symbol=ann.symbol)
        g.add_edge(node, ("stock", ann.symbol), relation="about")
    return g


def sector_themes(g: nx.Graph, shortlist: list[str], min_size: int = 2) -> dict[str, list[str]]:
    """Shortlisted stocks sharing a sector, grouped into one theme each
    (instead of N separate ideas). Sectors with fewer than `min_size`
    shortlisted stocks aren't a theme."""
    themes: dict[str, list[str]] = {}
    for symbol in shortlist:
        node = ("stock", symbol)
        if node not in g:
            continue
        for neighbour in g.neighbors(node):
            if g.edges[node, neighbour]["relation"] == "belongs_to":
                themes.setdefault(neighbour[1], []).append(symbol)
    return {sector: members for sector, members in themes.items() if len(members) >= min_size}


def peer_events(g: nx.Graph, symbol: str, as_of: date, within_days: int = 30) -> list[str]:
    """Evidence ids of recent positive announcements by this stock's peers
    (a peer's strong results or order win -- possible spillover)."""
    node = ("stock", symbol)
    if node not in g:
        return []
    found = []
    for peer in g.neighbors(node):
        if g.edges[node, peer]["relation"] != "peer_of":
            continue
        found.extend(_recent_positive_events(g, peer, as_of, within_days))
    return sorted(found)


def events_near_move_start(g: nx.Graph, symbol: str, move_start: date | None, window_days: int = 5) -> list[str]:
    """Announcements about the stock within `window_days` of when its
    current move began -- did it start right after an event?"""
    node = ("stock", symbol)
    if move_start is None or node not in g:
        return []
    found = []
    for neighbour in g.neighbors(node):
        data = g.nodes[neighbour]
        if data.get("kind") == "announcement" and abs((data["date"] - move_start).days) <= window_days:
            found.append(neighbour[1])
    return sorted(found)


def _recent_positive_events(g: nx.Graph, stock_node, as_of: date, within_days: int) -> list[str]:
    cutoff = as_of - timedelta(days=within_days)
    out = []
    for neighbour in g.neighbors(stock_node):
        data = g.nodes[neighbour]
        if (
            data.get("kind") == "announcement"
            and cutoff <= data["date"] <= as_of
            and any(k in data["type"].lower() for k in POSITIVE_EVENT_KEYWORDS)
        ):
            out.append(neighbour[1])
    return out

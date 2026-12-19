from __future__ import annotations

import argparse
import csv
import json
import random
import urllib.request
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Protocol

import duckdb

from . import db
from .config import settings
from .features import compute_features, market_features
from .outcomes import WINDOW_DAYS, Bar, Outcome, label_pick
from .ranking import code_score
from .signals import evaluate_signals

# Replay one date per week, run the queries as of that date, rank candidates
# by a deterministic code score, and label the top N with the
# +10%-before--5% rule. This does not run the LLM research agent.
#   picks     -- only the top N by code score
#   screened  -- every query match, for comparison only
#   universe  -- a seeded random sample of all stocks trading that day

TOP_N = 10
UNIVERSE_SAMPLE = 100
# Assumed round-trip cost (brokerage, STT, slippage) in % of the position.
# A guess, stated in the report; change it with --cost-pct.
COST_PCT = 0.25
GROUPS = ("picks", "screened", "universe")


@dataclass(frozen=True)
class Candidate:
    symbol: str
    queries_passed: int


class ShortlistProvider(Protocol):
    def __call__(self, mode: str, as_of: date) -> list[Candidate]: ...


class ApiShortlistProvider:
    """Fetches a read-only historical shortlist from Spring Boot, using the
    app's queries.yaml without starting a live research job."""

    def __init__(self, base_url: str = "http://localhost:8080"):
        self.base_url = base_url.rstrip("/")

    def __call__(self, mode: str, as_of: date) -> list[Candidate]:
        request = urllib.request.Request(
            f"{self.base_url}/api/backtest/shortlists/{mode}?asOf={as_of.isoformat()}", method="GET"
        )
        with urllib.request.urlopen(request, timeout=120) as response:
            entries = json.load(response)
        if not isinstance(entries, list):
            raise ValueError("Backtest shortlist API returned an invalid response: expected a list of entries.")

        candidates = []
        for entry in entries:
            if (
                not isinstance(entry, dict)
                or not isinstance(entry.get("symbol"), str)
                or not isinstance(entry.get("queriesPassed"), list)
                or not all(isinstance(query, str) for query in entry["queriesPassed"])
            ):
                raise ValueError("Backtest shortlist API returned an invalid shortlist entry.")
            candidates.append(Candidate(entry["symbol"], len(entry["queriesPassed"])))
        return candidates


@dataclass(frozen=True)
class Row:
    mode: str
    as_of: date
    symbol: str
    group: str
    status: str
    days_taken: int | None
    return_pct: float | None  # after costs; None when status is open / no_data
    queries_passed: int | None
    score: float | None
    regime: str  # nifty_above_200dma | nifty_below_200dma | unknown


def replay_dates(trading_days: list[date], start: date, end: date, window: int) -> list[date]:
    """First trading day of each calendar week inside [start, end], leaving
    `window` trading days after it so every pick has its full window."""
    usable = trading_days[: max(len(trading_days) - window, 0)]
    seen_weeks, out = set(), []
    for d in usable:
        if not (start <= d <= end):
            continue
        week = d.isocalendar()[:2]
        if week not in seen_weeks:
            seen_weeks.add(week)
            out.append(d)
    return out


def _forward_outcome(con, symbol: str, as_of: date, entry: float, window: int, last_data_date: date) -> Outcome:
    rows = con.execute(
        "SELECT open, high, low, close FROM daily_prices WHERE symbol = ? AND date > ? ORDER BY date LIMIT ?",
        [symbol, as_of, window],
    ).fetchall()
    stopped = con.execute(
        "SELECT count(*) FROM daily_prices WHERE symbol = ? AND date = ?", [symbol, last_data_date]
    ).fetchone()[0] == 0
    return label_pick(entry, [Bar(*r) for r in rows], window, stopped_trading=stopped)


def _row(mode, as_of, symbol, group, outcome, cost_pct, queries_passed, score, regime) -> Row:
    net = None if outcome.end_return_pct is None else outcome.end_return_pct - cost_pct
    return Row(mode, as_of, symbol, group, outcome.status, outcome.days_taken, net, queries_passed, score, regime)


def run_backtest(
    con: duckdb.DuckDBPyConnection,
    provider: ShortlistProvider,
    modes: tuple[str, ...] = ("swing", "recovery"),
    start: date | None = None,
    end: date | None = None,
    top_n: int = TOP_N,
    universe_sample: int = UNIVERSE_SAMPLE,
    cost_pct: float = COST_PCT,
    seed: int = 7,
) -> list[Row]:
    trading_days = [r[0] for r in con.execute("SELECT DISTINCT date FROM daily_prices ORDER BY date").fetchall()]
    if not trading_days:
        return []
    start, end = start or trading_days[0], end or trading_days[-1]
    last_data_date = trading_days[-1]
    rng = random.Random(seed)
    rows: list[Row] = []

    for mode in modes:
        window = WINDOW_DAYS[mode]
        for as_of in replay_dates(trading_days, start, end, window):
            market = market_features(con, as_of)
            above = market["nifty_above_200dma"]
            regime = "unknown" if above is None else ("nifty_above_200dma" if above else "nifty_below_200dma")

            candidates = provider(mode, as_of)
            features = compute_features(con, [c.symbol for c in candidates], as_of, market)
            scored = []
            for c in candidates:
                f = features.get(c.symbol)
                if not f:  # no price on the date (shouldn't happen for a query hit): can't trade it
                    continue
                signals = evaluate_signals(f, mode, c.queries_passed)
                scored.append((code_score(f, signals, c.queries_passed), c, f["close"]))
            # Highest score first; symbol breaks ties so a run is reproducible.
            scored.sort(key=lambda t: (-t[0], t[1].symbol))

            for rank, (score, c, close) in enumerate(scored):
                outcome = _forward_outcome(con, c.symbol, as_of, close, window, last_data_date)
                if rank < top_n:
                    rows.append(_row(mode, as_of, c.symbol, "picks", outcome, cost_pct, c.queries_passed, score, regime))
                rows.append(_row(mode, as_of, c.symbol, "screened", outcome, cost_pct, c.queries_passed, score, regime))

            on_day = con.execute(
                "SELECT symbol, close FROM daily_prices WHERE date = ? AND close > 0 ORDER BY symbol", [as_of]
            ).fetchall()
            for symbol, close in rng.sample(on_day, min(universe_sample, len(on_day))):
                outcome = _forward_outcome(con, symbol, as_of, close, window, last_data_date)
                rows.append(_row(mode, as_of, symbol, "universe", outcome, cost_pct, None, None, regime))
    return rows


def _stats(rows: list[Row]) -> dict:
    """Win-rate stats count only decided picks (win/loss/timeout); open and
    no_data picks are left out, per the HLD."""
    decided = [r for r in rows if r.status in ("win", "loss", "timeout")]
    if not decided:
        return {"n": 0, "wins": 0, "hit_rate_pct": None, "avg_return_pct": None}
    wins = sum(r.status == "win" for r in decided)
    return {
        "n": len(decided),
        "wins": wins,
        "hit_rate_pct": wins / len(decided) * 100,
        "avg_return_pct": sum(r.return_pct for r in decided) / len(decided),
    }


def summarize(rows: list[Row], mode: str) -> dict:
    mode_rows = [r for r in rows if r.mode == mode]
    by_group = {g: _stats([r for r in mode_rows if r.group == g]) for g in GROUPS}
    picks = [r for r in mode_rows if r.group == "picks"]
    regimes = sorted({r.regime for r in picks})
    years = sorted({r.as_of.year for r in picks})
    return {
        "by_group": by_group,
        "picks_by_regime": {g: _stats([r for r in picks if r.regime == g]) for g in regimes},
        "picks_by_year": {y: _stats([r for r in picks if r.as_of.year == y]) for y in years},
        "replay_dates": len({r.as_of for r in mode_rows}),
    }


def _fmt(v, suffix="") -> str:
    return "n/a" if v is None else f"{v:.1f}{suffix}"


def format_report(rows: list[Row], cost_pct: float, modes=("swing", "recovery")) -> str:
    lines = ["# Backtest results", ""]
    lines += [
        "This is a code-only replay; it does not run the LLM research agent. "
        "The picks group contains only the top N candidates by code score (`--top-n`, default 10). "
        "The screened group contains all query matches for comparison, not selected picks.",
        "",
        f"Assumed round-trip cost: {cost_pct}%. Entry = close on the replay date; target +10%, stop -5%; "
        "window 30 trading days (swing) / 60 (recovery). Picks and screened stats count only decided outcomes "
        "(win / loss / time-out).",
        "",
    ]
    for mode in modes:
        s = summarize(rows, mode)
        lines += [f"## {mode.capitalize()} mode ({s['replay_dates']} replay dates)", ""]
        lines += ["| Group | Decided | Hit rate % | Avg return % (after costs) |", "| --- | --- | --- | --- |"]
        for g, st in s["by_group"].items():
            lines.append(f"| {g} | {st['n']} | {_fmt(st['hit_rate_pct'])} | {_fmt(st['avg_return_pct'])} |")
        lines += ["", "Picks by market condition:", "", "| Condition | Decided | Hit rate % | Avg return % |", "| --- | --- | --- | --- |"]
        for g, st in s["picks_by_regime"].items():
            lines.append(f"| {g} | {st['n']} | {_fmt(st['hit_rate_pct'])} | {_fmt(st['avg_return_pct'])} |")
        lines += ["", "Picks by year:", "", "| Year | Decided | Hit rate % | Avg return % |", "| --- | --- | --- | --- |"]
        for y, st in s["picks_by_year"].items():
            lines.append(f"| {y} | {st['n']} | {_fmt(st['hit_rate_pct'])} | {_fmt(st['avg_return_pct'])} |")
        lines.append("")
    lines += ["Judge scores are not included because this replay does not run the LLM research pipeline.", ""]
    return "\n".join(lines)


def write_outputs(rows: list[Row], cost_pct: float, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "backtest_rows.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(Row.__dataclass_fields__.keys())
        for r in rows:
            writer.writerow([getattr(r, k) for k in Row.__dataclass_fields__])
    report = out_dir / "backtest_report.md"
    report.write_text(format_report(rows, cost_pct), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Replay the weekly picks over history and score them.")
    parser.add_argument("--api-url", default="http://localhost:8080", help="running Spring Boot service")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--top-n", type=int, default=TOP_N)
    parser.add_argument("--universe-sample", type=int, default=UNIVERSE_SAMPLE)
    parser.add_argument("--cost-pct", type=float, default=COST_PCT)
    parser.add_argument("--out", type=Path, default=settings.data_dir / "backtest")
    args = parser.parse_args(argv)

    con = db.connect(settings.duckdb_path, read_only=True)
    try:
        rows = run_backtest(
            con, ApiShortlistProvider(args.api_url), start=args.start, end=args.end, top_n=args.top_n,
            universe_sample=args.universe_sample, cost_pct=args.cost_pct,
        )
    finally:
        con.close()
    print(f"Wrote {write_outputs(rows, args.cost_pct, args.out)}")


if __name__ == "__main__":
    main()

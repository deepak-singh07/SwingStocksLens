from io import BytesIO
from datetime import date, timedelta
from unittest.mock import patch

import pytest

from engine.backtest import ApiShortlistProvider, Candidate, format_report, replay_dates, run_backtest, summarize
from engine.ranking import code_score

START = date(2026, 1, 5)  # a Monday


def _weekdays(n):
    days, d = [], START
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def _seed(con, symbol, closes, days):
    con.execute("INSERT INTO stocks (symbol) VALUES (?) ON CONFLICT DO NOTHING", [symbol])
    con.executemany(
        "INSERT INTO daily_prices (symbol, date, open, high, low, close, volume) VALUES (?,?,?,?,?,?,?)",
        [[symbol, d, c, c, c, c, 1000] for d, c in zip(days, closes)],
    )


def test_replay_dates_are_one_per_week_and_leave_room_for_the_window():
    days = _weekdays(30)  # 6 weeks
    out = replay_dates(days, days[0], days[-1], window=10)
    assert out == [days[0], days[5], days[10], days[15]]  # Mondays; later weeks lack 10 days after
    assert replay_dates(days, days[0], days[-1], window=100) == []


def test_replay_dates_respect_start_and_end():
    days = _weekdays(30)
    assert replay_dates(days, days[5], days[10], window=5) == [days[5], days[10]]


def test_api_shortlist_provider_uses_read_only_historical_endpoint():
    response = BytesIO(
        b'[{"symbol":"AAA","queriesPassed":["M1","M3"],"preScore":8.0}]'
    )
    with patch("engine.backtest.urllib.request.urlopen", return_value=response) as urlopen:
        candidates = ApiShortlistProvider("http://localhost:8080/")("swing", START)

    request = urlopen.call_args.args[0]
    assert request.full_url == "http://localhost:8080/api/backtest/shortlists/swing?asOf=2026-01-05"
    assert request.get_method() == "GET"
    assert candidates == [Candidate("AAA", 2)]


def test_api_shortlist_provider_rejects_job_response():
    response = BytesIO(b'{"jobId":1,"runId":2}')
    with patch("engine.backtest.urllib.request.urlopen", return_value=response):
        with pytest.raises(ValueError, match="expected a list"):
            ApiShortlistProvider()("swing", START)


def test_code_score_rewards_multi_hits_and_signals_and_penalises_warnings():
    base = code_score({"return_3m_pct": 20.0}, [], 1)
    assert base == 2.0
    assert code_score({"return_3m_pct": 20.0}, [], 2) == base + 2.0
    assert code_score({"return_3m_pct": 20.0}, ["NEAR_ATH"], 1) == base + 1.0
    assert code_score({"return_3m_pct": 20.0}, ["PROMOTER_SELLING_OR_PLEDGE"], 1) == base - 2.0
    assert code_score({}, [], 1) == 0.0


def test_backtest_labels_top_picks_screened_and_universe(con):
    days = _weekdays(60)
    flat = [100.0] * 60
    winner = [100.0] * 5 + [100.0 + i * 3 for i in range(55)]  # climbs fast after the first week
    loser = [100.0] * 5 + [100.0 - i * 2 for i in range(55)]
    _seed(con, "WIN", winner, days)
    _seed(con, "LOSE", loser, days)
    _seed(con, "FLAT", flat, days)

    def provider(mode, as_of):
        return [Candidate("WIN", 1), Candidate("LOSE", 1)]

    rows = run_backtest(con, provider, modes=("swing",), top_n=1, universe_sample=3, cost_pct=0.0)

    assert {r.group for r in rows} == {"picks", "screened", "universe"}
    first = days[0]
    screened_first = {r.symbol: r for r in rows if r.group == "screened" and r.as_of == first}
    assert set(screened_first) == {"WIN", "LOSE"}
    assert screened_first["WIN"].status == "win" and screened_first["LOSE"].status == "loss"
    # top_n=1 -> one pick per replay date, and the ranking is deterministic
    picks = [r for r in rows if r.group == "picks"]
    assert len(picks) == len({r.as_of for r in picks})
    assert all(r.regime == "unknown" for r in rows)  # no index data loaded


def test_picks_are_only_the_highest_scored_candidates(con, monkeypatch):
    days = _weekdays(40)
    _seed(con, "TOP", [100.0] * len(days), days)
    _seed(con, "LOW", [100.0] * len(days), days)
    monkeypatch.setattr(
        "engine.backtest.compute_features",
        lambda con, symbols, as_of, market: {
            symbol: {"close": 100.0, "return_3m_pct": 100.0 if symbol == "TOP" else -100.0}
            for symbol in symbols
        },
    )

    rows = run_backtest(
        con, lambda mode, as_of: [Candidate("LOW", 1), Candidate("TOP", 1)],
        modes=("swing",), top_n=1, universe_sample=0, cost_pct=0.0,
    )

    picks = [row for row in rows if row.group == "picks"]
    assert picks
    assert {row.symbol for row in picks} == {"TOP"}
    first_screened = {row.symbol for row in rows if row.group == "screened" and row.as_of == days[0]}
    assert first_screened == {"LOW", "TOP"}


def test_costs_are_subtracted_from_decided_picks_only(con):
    days = _weekdays(45)
    _seed(con, "WIN", [100.0] + [100.0 + i * 5 for i in range(1, len(days))], days)
    rows = run_backtest(con, lambda m, d: [Candidate("WIN", 1)], modes=("swing",), top_n=1, universe_sample=0, cost_pct=0.25)
    win = next(r for r in rows if r.group == "picks")
    assert win.status == "win" and round(win.return_pct, 6) == 9.75


def test_summary_and_report_use_only_decided_picks(con):
    days = _weekdays(40)
    _seed(con, "WIN", [100.0] + [100.0 + i * 5 for i in range(1, 40)], days)
    rows = run_backtest(con, lambda m, d: [Candidate("WIN", 1)], modes=("swing",), top_n=1, universe_sample=0, cost_pct=0.0)
    s = summarize(rows, "swing")
    assert s["by_group"]["picks"]["hit_rate_pct"] == 100.0
    assert s["by_group"]["universe"]["n"] == 0 and s["by_group"]["universe"]["hit_rate_pct"] is None
    report = format_report(rows, 0.0, modes=("swing",))
    assert "## Swing mode" in report and "n/a" in report
    assert "does not run the LLM research agent" in report
    assert "screened group contains all query matches for comparison" in report

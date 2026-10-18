from __future__ import annotations

from datetime import date, timedelta
from statistics import mean, median

import duckdb

NIFTY = "NIFTY 50"

# Trading-day windows (a trading year is ~250 days, matching metrics.py).
_MONTH, _QUARTER, _HALF, _YEAR = 21, 63, 126, 250

Features = dict[str, float | None]


def feature_id(symbol: str, name: str) -> str:
    """The HLD's evidence id for a measurement, e.g. M:TATAMOTORS:return_1w_pct."""
    return f"M:{symbol}:{name}"


# Every figure below is None, never a guess, when the history it needs
# isn't there. With only a few weeks of prices loaded, most long-window
# figures (200-day average, 12-month return, 5-year P/E median...) are
# None -- that's the data being honest, and signals built on them stay off.


def _sma(values: list[float], n: int) -> float | None:
    return mean(values[-n:]) if len(values) >= n else None


def _sma_n_days_ago(values: list[float], n: int, ago: int) -> float | None:
    return mean(values[-n - ago : -ago]) if len(values) >= n + ago else None


def _pct_vs(price: float, base: float | None) -> float | None:
    return (price / base - 1) * 100 if base else None


def _return(closes: list[float], n: int) -> float | None:
    return _pct_vs(closes[-1], closes[-1 - n]) if len(closes) > n else None


def _seasonal_return(dates: list[date], closes: list[float], as_of: date, weeks: int = 4) -> float | None:
    """Average return over the `weeks` weeks starting on this calendar date,
    across earlier years (at least 3 of them), using each year's nearest
    trading day. Window is *forward* from the same date: 'what usually
    happens next at this time of year'."""
    returns = []
    for years_back in range(1, 11):
        try:
            start_target = as_of.replace(year=as_of.year - years_back)
        except ValueError:  # 29 Feb
            start_target = as_of.replace(year=as_of.year - years_back, day=28)
        end_target = start_target + timedelta(weeks=weeks)
        start_i = _nearest_index(dates, start_target)
        end_i = _nearest_index(dates, end_target)
        if start_i is None or end_i is None or end_i <= start_i:
            continue
        returns.append((closes[end_i] / closes[start_i] - 1) * 100)
    return mean(returns) if len(returns) >= 3 else None


def _nearest_index(dates: list[date], target: date, max_gap_days: int = 5) -> int | None:
    best, best_gap = None, None
    for i, d in enumerate(dates):
        gap = abs((d - target).days)
        if best_gap is None or gap < best_gap:
            best, best_gap = i, gap
    return best if best_gap is not None and best_gap <= max_gap_days else None


def find_move_start(dates: list[date], closes: list[float], lookback: int = 30) -> date | None:
    """Date of the lowest close in the last `lookback` sessions, if price has
    since risen at least 5% from it -- i.e. where the current move began."""
    if len(closes) < 2:
        return None
    window = closes[-lookback:]
    low_i = len(closes) - len(window) + window.index(min(window))
    if closes[-1] >= closes[low_i] * 1.05:
        return dates[low_i]
    return None


def _earnings_features(con, symbol: str, as_of: date) -> Features:
    rows = con.execute(
        """
        SELECT quarter_end, announced_date, sales, net_profit
        FROM quarterly_results WHERE symbol = ? AND announced_date <= ?
        ORDER BY quarter_end
        """,
        [symbol, as_of],
    ).fetchall()
    out: Features = {
        "latest_qtr_sales_yoy_pct": None,
        "latest_qtr_profit_yoy_pct": None,
        "profit_yoy_pct_q1": None,  # oldest of the last 3 quarters
        "profit_yoy_pct_q2": None,
        "profit_yoy_pct_q3": None,  # latest quarter
        "days_since_results": None,
    }
    if not rows:
        return out
    out["days_since_results"] = float((as_of - rows[-1][1]).days)

    by_quarter = {r[0]: r for r in rows}

    def yoy(quarter_end: date, col: int) -> float | None:
        cur = by_quarter.get(quarter_end)
        prev = next((r for r in rows if abs((quarter_end - r[0]).days - 365) <= 10), None)
        if cur is None or prev is None or cur[col] is None or not prev[col] or prev[col] <= 0:
            return None
        return (cur[col] / prev[col] - 1) * 100

    latest = rows[-1][0]
    out["latest_qtr_sales_yoy_pct"] = yoy(latest, 2)
    out["latest_qtr_profit_yoy_pct"] = yoy(latest, 3)
    last3 = [r[0] for r in rows[-3:]]
    if len(last3) == 3:
        out["profit_yoy_pct_q1"], out["profit_yoy_pct_q2"], out["profit_yoy_pct_q3"] = (yoy(q, 3) for q in last3)
    return out


def _ownership_features(con, symbol: str, as_of: date) -> Features:
    rows = con.execute(
        """
        SELECT promoter_pct, pledged_pct FROM shareholding
        WHERE symbol = ? AND filed_date <= ? ORDER BY quarter_end DESC LIMIT 2
        """,
        [symbol, as_of],
    ).fetchall()
    out: Features = {"promoter_pct": None, "promoter_pct_change": None, "pledged_pct_change": None}
    if rows:
        out["promoter_pct"] = rows[0][0]
    if len(rows) == 2:
        if rows[0][0] is not None and rows[1][0] is not None:
            out["promoter_pct_change"] = rows[0][0] - rows[1][0]
        if rows[0][1] is not None and rows[1][1] is not None:
            out["pledged_pct_change"] = rows[0][1] - rows[1][1]
    return out


def market_features(con: duckdb.DuckDBPyConnection, as_of: date) -> Features:
    """Market-wide context, the same for every stock in a run."""
    out: Features = {
        "nifty_above_200dma": None,
        "nifty_down_from_52w_high_pct": None,
        "pct_stocks_above_50dma": None,
    }
    nifty = [r[0] for r in con.execute(
        "SELECT close FROM index_prices WHERE index_name = ? AND date <= ? ORDER BY date",
        [NIFTY, as_of],
    ).fetchall()]
    if nifty:
        sma200 = _sma(nifty, 200)
        if sma200 is not None:
            out["nifty_above_200dma"] = 1.0 if nifty[-1] > sma200 else 0.0
        if len(nifty) >= _YEAR:
            out["nifty_down_from_52w_high_pct"] = (max(nifty[-_YEAR:]) - nifty[-1]) / max(nifty[-_YEAR:]) * 100

    row = con.execute(
        """
        WITH ranked AS (
            SELECT symbol, date, close,
                   AVG(close) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS sma50,
                   COUNT(*) OVER (PARTITION BY symbol ORDER BY date ROWS BETWEEN 49 PRECEDING AND CURRENT ROW) AS n
            FROM daily_prices WHERE date <= ? AND date > ? - INTERVAL 100 DAY
        )
        SELECT AVG(CASE WHEN close > sma50 THEN 1.0 ELSE 0.0 END) * 100, COUNT(*)
        FROM ranked WHERE date = ? AND n = 50
        """,
        [as_of, as_of, as_of],
    ).fetchone()
    # Breadth over a handful of stocks that happen to have 50 days of
    # history isn't breadth; require a meaningful sample.
    if row and row[1] >= 100:
        out["pct_stocks_above_50dma"] = row[0]
    return out


def compute_features(
    con: duckdb.DuckDBPyConnection, symbols: list[str], as_of: date, market: Features | None = None
) -> dict[str, Features]:
    """About 60 named measurements per symbol as of `as_of`, using only
    data public by then (fundamentals joined on announced/filed date)."""
    if not symbols:
        return {}
    market = market if market is not None else market_features(con, as_of)
    nifty_rows = con.execute(
        "SELECT date, close FROM index_prices WHERE index_name = ? AND date <= ? ORDER BY date",
        [NIFTY, as_of],
    ).fetchall()
    nifty_closes = [r[1] for r in nifty_rows]

    sectors = dict(con.execute(
        f"SELECT symbol, sector FROM stocks WHERE symbol IN ({','.join('?' * len(symbols))})", symbols
    ).fetchall())
    sector_down = _sector_drawdowns(con, as_of)

    result: dict[str, Features] = {}
    for symbol in symbols:
        rows = con.execute(
            """
            SELECT date, high, close, volume, delivery_pct FROM daily_prices
            WHERE symbol = ? AND date <= ? ORDER BY date
            """,
            [symbol, as_of],
        ).fetchall()
        if not rows or rows[-1][0] != as_of:
            result[symbol] = {}  # no price on the as-of date: nothing to compute
            continue
        dates = [r[0] for r in rows]
        highs = [r[1] for r in rows]
        closes = [r[2] for r in rows]
        volumes = [float(r[3] or 0) for r in rows]
        delivery = [r[4] for r in rows]
        close = closes[-1]

        f: Features = {"close": close}

        # Trend
        for n in (20, 50, 150, 200):
            sma = _sma(closes, n)
            f[f"sma_{n}"] = sma
            f[f"price_vs_sma_{n}_pct"] = _pct_vs(close, sma)
        sma50_before = _sma_n_days_ago(closes, 50, 10)
        sma200_before = _sma_n_days_ago(closes, 200, 10)
        f["sma_50_rising"] = None if f["sma_50"] is None or sma50_before is None else float(f["sma_50"] > sma50_before)
        f["sma_200_rising"] = None if f["sma_200"] is None or sma200_before is None else float(f["sma_200"] > sma200_before)

        # Strength
        for label, n in (("1m", _MONTH), ("3m", _QUARTER), ("6m", _HALF), ("12m", _YEAR)):
            stock_ret = _return(closes, n)
            f[f"return_{label}_pct"] = stock_ret
            nifty_ret = _return(nifty_closes, n)
            f[f"return_{label}_vs_nifty_pct"] = (
                stock_ret - nifty_ret if stock_ret is not None and nifty_ret is not None else None
            )
        high_52w = max(highs[-_YEAR:])
        f["down_from_52w_high_pct"] = (high_52w - close) / high_52w * 100 if high_52w else None
        ath = max(highs)
        f["down_from_ath_pct"] = (ath - close) / ath * 100 if ath else None
        sector = sectors.get(symbol)
        f["sector_down_from_52w_high_pct"] = sector_down.get(sector) if sector else None

        # Base and breakout
        prior_20_high = max(highs[-21:-1]) if len(highs) >= 21 else None
        f["close_above_prior_20d_high"] = None if prior_20_high is None else float(close > prior_20_high)
        avg_vol_50_prior = mean(volumes[-51:-1]) if len(volumes) >= 51 else None
        f["breakout_volume_ratio"] = volumes[-1] / avg_vol_50_prior if avg_vol_50_prior else None

        # Volume and delivery
        recent_delivery = [d for d in delivery[-20:] if d is not None]
        f["delivery_pct"] = delivery[-1]
        f["delivery_pct_avg_20d"] = mean(recent_delivery) if len(recent_delivery) >= 15 else None
        f["delivery_vs_avg_20d"] = (
            delivery[-1] - f["delivery_pct_avg_20d"]
            if delivery[-1] is not None and f["delivery_pct_avg_20d"] is not None
            else None
        )
        up_vols = [volumes[i] for i in range(-20, 0) if len(closes) > 20 and closes[i] > closes[i - 1]]
        down_vols = [volumes[i] for i in range(-20, 0) if len(closes) > 20 and closes[i] < closes[i - 1]]
        f["up_vs_down_day_volume_ratio_20d"] = (
            mean(up_vols) / mean(down_vols) if up_vols and down_vols and mean(down_vols) else None
        )

        # Recovery-mode price action
        recent_low, prior_low = min(closes[-10:]), min(closes[-20:-10]) if len(closes) >= 20 else None
        f["higher_low_10d"] = None if prior_low is None else float(recent_low > prior_low)

        # Earnings, ownership
        f.update(_earnings_features(con, symbol, as_of))
        f.update(_ownership_features(con, symbol, as_of))

        # Valuation: today's P/E against this stock's own 5-year median.
        pe_rows = con.execute(
            "SELECT date, pe FROM daily_metrics WHERE symbol = ? AND date <= ? AND pe IS NOT NULL ORDER BY date DESC LIMIT 1250",
            [symbol, as_of],
        ).fetchall()
        f["pe"] = pe_rows[0][1] if pe_rows and pe_rows[0][0] == as_of else None
        # A "5-year" median needs most of 5 years of daily P/E behind it.
        f["pe_5y_median"] = median(r[1] for r in pe_rows) if len(pe_rows) >= 1000 else None
        f["pe_vs_own_5y_median"] = (
            f["pe"] / f["pe_5y_median"] if f["pe"] is not None and f["pe_5y_median"] else None
        )

        # Corporate actions
        days_since_action = con.execute(
            "SELECT min(date_diff('day', ex_date, ?)) FROM corporate_actions WHERE symbol = ? AND ex_date <= ?",
            [as_of, symbol, as_of],
        ).fetchone()[0]
        f["days_since_corporate_action"] = None if days_since_action is None else float(days_since_action)

        f["seasonal_4w_avg_return_pct"] = _seasonal_return(dates, closes, as_of)
        f.update(market)
        result[symbol] = f
    return result


def _sector_drawdowns(con: duckdb.DuckDBPyConnection, as_of: date) -> dict[str, float]:
    """Median 'down from 52-week high' of each sector's stocks on `as_of`."""
    rows = con.execute(
        """
        SELECT s.sector, m.down_from_52w_high_pct FROM daily_metrics m
        JOIN stocks s USING (symbol)
        WHERE m.date = ? AND s.sector IS NOT NULL AND m.down_from_52w_high_pct IS NOT NULL
        """,
        [as_of],
    ).fetchall()
    grouped: dict[str, list[float]] = {}
    for sector, down in rows:
        grouped.setdefault(sector, []).append(down)
    return {s: median(v) for s, v in grouped.items() if len(v) >= 3}

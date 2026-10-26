package com.swingstockslens.api.picks;

import java.time.LocalDate;
import java.util.List;

/**
 * The HLD's "Check Past Picks: the exact rules" -- the same rules as the
 * Python engine's outcomes.py (which the backtest uses), so the live button
 * and the backtest judge a pick identically.
 *
 * Each pick is walked forward one trading day at a time, using that day's
 * high and low, against levels fixed on the pick date.
 */
public final class OutcomeLabeler {

    public static final double TARGET_MULT = 1.10;
    public static final double STOP_MULT = 0.95;

    public record Bar(LocalDate date, double open, double high, double low, double close) {
    }

    /** status: win | loss | timeout | open | no_data */
    public record Outcome(String status, LocalDate closedOn, Integer daysTaken, Double maxGainPct, Double maxDropPct,
                          Double endReturnPct) {
    }

    private OutcomeLabeler() {
    }

    /**
     * @param bars            the trading days after the pick date, in order
     * @param stoppedTrading  the stock has no price at the latest data date
     *                        (suspended or delisted): a window cut short for
     *                        that reason is no_data, not open
     */
    public static Outcome label(double entry, List<Bar> bars, int window, boolean stoppedTrading) {
        double target = entry * TARGET_MULT;
        double stop = entry * STOP_MULT;
        double maxGain = 0;
        double maxDrop = 0;

        int day = 0;
        for (Bar bar : bars.subList(0, Math.min(window, bars.size()))) {
            day++;
            maxGain = Math.max(maxGain, (bar.high() / entry - 1) * 100);
            maxDrop = Math.min(maxDrop, (bar.low() / entry - 1) * 100);
            // Both levels touched on the same day counts as a loss: daily data can't
            // show which came first, so assume the worse case.
            if (bar.low() <= stop) {
                double fill = Math.min(stop, bar.open());  // a gap below the stop fills at the open
                return new Outcome("loss", bar.date(), day, maxGain, maxDrop, (fill / entry - 1) * 100);
            }
            if (bar.high() >= target) {
                return new Outcome("win", bar.date(), day, maxGain, maxDrop, (TARGET_MULT - 1) * 100);
            }
        }

        if (bars.size() >= window) {
            Bar last = bars.get(window - 1);
            return new Outcome("timeout", last.date(), window, maxGain, maxDrop, (last.close() / entry - 1) * 100);
        }
        if (stoppedTrading) {
            return new Outcome("no_data", null, null, null, null, null);
        }
        return new Outcome("open", null, null, bars.isEmpty() ? null : maxGain, bars.isEmpty() ? null : maxDrop, null);
    }
}

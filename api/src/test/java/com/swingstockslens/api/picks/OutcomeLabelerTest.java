package com.swingstockslens.api.picks;

import com.swingstockslens.api.picks.OutcomeLabeler.Bar;
import com.swingstockslens.api.picks.OutcomeLabeler.Outcome;
import org.junit.jupiter.api.Test;

import java.time.LocalDate;
import java.util.ArrayList;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.within;

class OutcomeLabelerTest {

    private static final LocalDate DAY1 = LocalDate.of(2026, 10, 19);

    /** One bar per trading day starting the day after the pick: {open, high, low, close}. */
    private static List<Bar> bars(double[]... ohlc) {
        List<Bar> bars = new ArrayList<>();
        for (int i = 0; i < ohlc.length; i++) {
            bars.add(new Bar(DAY1.plusDays(i), ohlc[i][0], ohlc[i][1], ohlc[i][2], ohlc[i][3]));
        }
        return bars;
    }

    private static double[] flat(double price) {
        return new double[]{price, price, price, price};
    }

    @Test
    void hitting_the_target_is_a_win_that_day() {
        Outcome o = OutcomeLabeler.label(100, bars(flat(100), new double[]{100, 111, 99, 105}), 20, false);
        assertThat(o.status()).isEqualTo("win");
        assertThat(o.daysTaken()).isEqualTo(2);
        assertThat(o.closedOn()).isEqualTo(DAY1.plusDays(1));
        assertThat(o.endReturnPct()).isCloseTo(10.0, within(1e-9));
        assertThat(o.maxGainPct()).isCloseTo(11.0, within(1e-9));
    }

    @Test
    void hitting_the_stop_is_a_loss_at_the_stop_price() {
        Outcome o = OutcomeLabeler.label(100, bars(new double[]{99, 100, 94, 96}), 20, false);
        assertThat(o.status()).isEqualTo("loss");
        assertThat(o.endReturnPct()).isCloseTo(-5.0, within(1e-9));
        assertThat(o.maxDropPct()).isCloseTo(-6.0, within(1e-9));
    }

    @Test
    void touching_both_levels_on_one_day_counts_as_a_loss() {
        Outcome o = OutcomeLabeler.label(100, bars(new double[]{100, 112, 94, 100}), 20, false);
        assertThat(o.status()).isEqualTo("loss");
    }

    @Test
    void a_gap_below_the_stop_fills_at_the_open() {
        Outcome o = OutcomeLabeler.label(100, bars(new double[]{90, 92, 88, 91}), 20, false);
        assertThat(o.status()).isEqualTo("loss");
        assertThat(o.endReturnPct()).isCloseTo(-10.0, within(1e-9));
    }

    @Test
    void a_full_window_with_no_level_hit_times_out_with_the_last_close() {
        Outcome o = OutcomeLabeler.label(100, bars(flat(100), flat(103), flat(102)), 3, false);
        assertThat(o.status()).isEqualTo("timeout");
        assertThat(o.daysTaken()).isEqualTo(3);
        assertThat(o.endReturnPct()).isCloseTo(2.0, within(1e-9));
    }

    @Test
    void only_the_window_is_looked_at() {
        // The win on day 3 is outside a 2-day window.
        Outcome o = OutcomeLabeler.label(100, bars(flat(100), flat(101), new double[]{100, 120, 100, 120}), 2, false);
        assertThat(o.status()).isEqualTo("timeout");
    }

    @Test
    void a_window_not_over_yet_stays_open() {
        Outcome o = OutcomeLabeler.label(100, bars(flat(101), flat(102)), 20, false);
        assertThat(o.status()).isEqualTo("open");
        assertThat(o.closedOn()).isNull();
    }

    @Test
    void a_stock_that_stopped_trading_before_the_window_ended_has_no_data() {
        Outcome o = OutcomeLabeler.label(100, bars(flat(101)), 20, true);
        assertThat(o.status()).isEqualTo("no_data");
        assertThat(o.endReturnPct()).isNull();
    }
}

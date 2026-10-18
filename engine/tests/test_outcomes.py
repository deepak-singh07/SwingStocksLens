from engine.outcomes import Bar, label_pick


def bar(o=100.0, h=100.0, l=100.0, c=100.0):
    return Bar(o, h, l, c)


def test_target_hit_is_a_win_of_ten_percent():
    out = label_pick(100.0, [bar(), bar(h=111.0, c=110.0)], window=20)
    assert (out.status, out.days_taken, round(out.end_return_pct, 6)) == ("win", 2, 10.0)
    assert round(out.max_gain_pct, 6) == 11.0


def test_stop_hit_is_a_loss_of_five_percent():
    out = label_pick(100.0, [bar(l=94.0, c=96.0)], window=20)
    assert (out.status, out.days_taken) == ("loss", 1)
    assert round(out.end_return_pct, 6) == -5.0


def test_both_touched_same_day_is_a_loss():
    assert label_pick(100.0, [bar(h=112.0, l=94.0)], window=20).status == "loss"


def test_gap_down_through_the_stop_fills_at_the_open():
    out = label_pick(100.0, [bar(o=90.0, h=91.0, l=88.0, c=89.0)], window=20)
    assert out.status == "loss" and round(out.end_return_pct, 6) == -10.0


def test_timeout_returns_the_last_close():
    bars = [bar(c=102.0)] * 2 + [bar(c=98.0)]
    out = label_pick(100.0, bars, window=3)
    assert (out.status, out.days_taken, round(out.end_return_pct, 6)) == ("timeout", 3, -2.0)


def test_bars_after_the_window_are_ignored():
    assert label_pick(100.0, [bar(), bar(h=120.0)], window=1).status == "timeout"


def test_short_data_is_open_unless_the_stock_stopped_trading():
    assert label_pick(100.0, [bar()], window=20).status == "open"
    assert label_pick(100.0, [bar()], window=20, stopped_trading=True).status == "no_data"
    assert label_pick(100.0, [], window=20).status == "open"

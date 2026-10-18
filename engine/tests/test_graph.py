from datetime import date

from engine.graph import Announcement, build_graph, events_near_move_start, peer_events, sector_themes

STOCKS = {
    "AAA": {"sector": "IT", "group": None},
    "BBB": {"sector": "IT", "group": None},
    "CCC": {"sector": "Pharma", "group": None},
    "DDD": {"sector": None, "group": None},
}


def test_shortlisted_stocks_in_one_sector_form_a_theme():
    g = build_graph(STOCKS, [])
    assert sector_themes(g, ["AAA", "BBB", "CCC", "DDD"]) == {"IT": ["AAA", "BBB"]}


def test_a_lone_sector_stock_or_unknown_sector_is_not_a_theme():
    g = build_graph(STOCKS, [])
    assert sector_themes(g, ["AAA", "CCC", "DDD"]) == {}


def test_peer_order_win_is_surfaced_but_not_the_stocks_own_news():
    anns = [
        Announcement("E:BBB:2026-10-10:1", "BBB", date(2026, 10, 10), "Bagging/Receiving of orders/contracts"),
        Announcement("E:AAA:2026-10-11:1", "AAA", date(2026, 10, 11), "Bagging/Receiving of orders/contracts"),
        Announcement("E:BBB:2026-10-12:1", "BBB", date(2026, 10, 12), "Change in Directors"),
        Announcement("E:BBB:2026-08-01:1", "BBB", date(2026, 8, 1), "Financial Results"),  # too old
    ]
    g = build_graph(STOCKS, anns)
    assert peer_events(g, "AAA", date(2026, 10, 16)) == ["E:BBB:2026-10-10:1"]


def test_event_near_move_start():
    anns = [Announcement("E:AAA:2026-10-03:1", "AAA", date(2026, 10, 3), "Financial Results")]
    g = build_graph(STOCKS, anns)
    assert events_near_move_start(g, "AAA", date(2026, 10, 5)) == ["E:AAA:2026-10-03:1"]
    assert events_near_move_start(g, "AAA", date(2026, 10, 20)) == []
    assert events_near_move_start(g, "AAA", None) == []


def test_announcement_for_unknown_stock_is_ignored():
    g = build_graph(STOCKS, [Announcement("E:ZZZ:2026-10-03:1", "ZZZ", date(2026, 10, 3), "x")])
    assert not any(n[0] == "announcement" for n in g.nodes)

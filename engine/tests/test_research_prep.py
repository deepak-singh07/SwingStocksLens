from datetime import date, timedelta

from engine import db
from engine.announcements import AnnouncementRecord, EvidenceStore
from engine.holidays import HolidayCalendar
from engine.research_prep import prepare_research
from engine.sectors import save_sectors
from engine.sync import sync_market_data

from test_announcements import FakeEmbedding
from test_sync import FakeCorporateActionsFetcher, FakeFinancialResultsFetcher, FakePriceFetcher, FakeShareholdingFetcher

START = date(2026, 3, 1)


def _store(tmp_path):
    return EvidenceStore(tmp_path / "chroma", embedding_function=FakeEmbedding())


def _seed(con, symbol, closes, sector=None):
    con.execute("INSERT INTO stocks (symbol, sector) VALUES (?, ?) ON CONFLICT DO NOTHING", [symbol, sector])
    con.executemany(
        "INSERT INTO daily_prices (symbol, date, open, high, low, close, volume) VALUES (?,?,?,?,?,?,?)",
        [[symbol, START + timedelta(days=i), c, c, c, c, 1000] for i, c in enumerate(closes)],
    )
    return START + timedelta(days=len(closes) - 1)


def test_save_sectors_updates_known_symbols_only(con):
    con.execute("INSERT INTO stocks (symbol) VALUES ('AAA'), ('BBB')")
    assert save_sectors(con, {"AAA": "IT", "ZZZ": "Pharma"}) == 1
    assert con.execute("SELECT sector FROM stocks WHERE symbol = 'AAA'").fetchone()[0] == "IT"
    assert con.execute("SELECT sector FROM stocks WHERE symbol = 'BBB'").fetchone()[0] is None


def test_prepare_research_bundles_numbers_signals_evidence_and_themes(con, tmp_path):
    closes = [100.0] * 25 + [108.0]
    as_of = _seed(con, "AAA", closes, sector="IT")
    _seed(con, "BBB", closes, sector="IT")
    _seed(con, "CCC", closes)
    store = _store(tmp_path)
    store.add([
        AnnouncementRecord("1", "AAA", as_of, "Financial Results", "Profit up.", None),
        AnnouncementRecord("2", "BBB", as_of - timedelta(days=2), "Bagging/Receiving of orders/contracts", "Won an order.", None),
    ])

    out = prepare_research(con, store, "swing", as_of, {"AAA": 2, "BBB": 1, "CCC": 1})

    assert out["themes"] == {"IT": ["AAA", "BBB"]}
    aaa = out["stocks"]["AAA"]
    assert aaa["features"]["close"] == 108.0
    assert aaa["feature_ids"]["close"] == "M:AAA:close"
    assert "close_above_prior_20d_high" in aaa["feature_ids"]
    assert "MULTI_QUERY_HIT" in aaa["signals"] and "MULTI_QUERY_HIT" not in out["stocks"]["BBB"]["signals"]
    assert aaa["evidence"][0]["id"] == f"E:AAA:{as_of.isoformat()}:1"
    assert aaa["peer_events"] == [f"E:BBB:{(as_of - timedelta(days=2)).isoformat()}:1"]
    assert out["stocks"]["CCC"]["peer_events"] == []  # no sector, so no peers
    assert aaa["feature_ids"].get("sma_200") is None  # unknown stays absent, not zero


def test_sync_assigns_sectors_and_stores_announcements_when_given_the_fetchers(con, tmp_path):
    class Sectors:
        def fetch(self):
            return {"DEFAULT": "IT"}

    class Anns:
        def __init__(self):
            self.calls = []

        def fetch(self, a, b):
            self.calls.append((a, b))
            return [AnnouncementRecord("1", "DEFAULT", b, "Financial Results", "Done.", None)]

    anns, store = Anns(), _store(tmp_path)
    today = date(2026, 3, 5)
    db.set_last_fetched_date(con, date(2026, 3, 3))
    summary = sync_market_data(
        con, HolidayCalendar(tmp_path / "h.json", fetch_live=lambda year: []), FakePriceFetcher(), FakeCorporateActionsFetcher(),
        FakeFinancialResultsFetcher(), FakeShareholdingFetcher(), today=today, first_sync_years_back=0,
        sector_fetcher=Sectors(), announcement_fetcher=anns, evidence_store=store, announcements_days_back=30,
    )
    assert summary.sectors_assigned == 1 and summary.announcement_chunks == 1
    assert anns.calls == [(today - timedelta(days=30), today)]

    sync_market_data(
        con, HolidayCalendar(tmp_path / "h.json", fetch_live=lambda year: []), FakePriceFetcher(), FakeCorporateActionsFetcher(),
        FakeFinancialResultsFetcher(), FakeShareholdingFetcher(), today=today, first_sync_years_back=0,
        announcement_fetcher=anns, evidence_store=store,
    )
    assert anns.calls[1][0] == today  # resumes from the last successful check


def test_a_failing_announcement_fetch_is_reported_not_fatal(con, tmp_path):
    db.set_last_fetched_date(con, date(2026, 3, 3))
    class Boom:
        def fetch(self, a, b):
            raise RuntimeError("NSE down")

    summary = sync_market_data(
        con, HolidayCalendar(tmp_path / "h.json", fetch_live=lambda year: []), FakePriceFetcher(), FakeCorporateActionsFetcher(),
        FakeFinancialResultsFetcher(), FakeShareholdingFetcher(), today=date(2026, 3, 5), first_sync_years_back=0,
        announcement_fetcher=Boom(), evidence_store=_store(tmp_path),
    )
    assert "NSE down" in summary.announcements_error
    assert summary.days_fetched  # prices still saved

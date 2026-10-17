from datetime import date


def test_schema_creates_expected_tables(con):
    tables = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
    assert {"stocks", "daily_prices", "index_prices", "corporate_actions", "sync_state"} <= tables


def test_last_fetched_date_starts_none(con):
    from engine import db

    assert db.get_last_fetched_date(con) is None


def test_last_fetched_date_round_trips(con):
    from engine import db

    db.set_last_fetched_date(con, date(2026, 10, 16))
    assert db.get_last_fetched_date(con) == date(2026, 10, 16)

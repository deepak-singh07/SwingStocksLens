from datetime import date

import pytest

from engine.bhavcopy import BhavcopyUnavailable, parse_delivery_csv, parse_price_csv

OLD_FORMAT_CSV = (
    "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,\n"
    "20MICRONS,EQ,35.55,37.5,34.75,35.9,35.95,35.2,258669,9428181.1,04-JAN-2016,823,INE144J01027,\n"
    "SOMEBOND,GB,100,100,100,100,100,100,10,1000,04-JAN-2016,2,INE000000000,\n"
)

UDIFF_FORMAT_CSV = (
    "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,"
    "StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,"
    "SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,"
    "Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4\n"
    "2026-10-16,2026-10-16,CM,NSE,STK,1,INE000000001,TATAMOTORS,EQ,,,,,"
    "TATA MOTORS,500,510,495,505,505,498,,505,,,100000,50500000,1000,F1,1,,,,,\n"
    "2026-10-16,2026-10-16,CM,NSE,STK,2,IN0020200104,SGBJUN28,GB,,,,,2.5%GOLDBONDS,14600,14649.85,"
    "14600,14649.85,14649.85,14594.81,,14649.85,,,4,58499.7,4,F1,1,,,,,\n"
)

DELIVERY_CSV = (
    "SYMBOL, SERIES, DATE1, PREV_CLOSE, OPEN_PRICE, HIGH_PRICE, LOW_PRICE, LAST_PRICE, CLOSE_PRICE, "
    "AVG_PRICE, TTL_TRD_QNTY, TURNOVER_LACS, NO_OF_TRADES, DELIV_QTY, DELIV_PER\n"
    "TATAMOTORS, EQ, 16-Oct-2026, 498, 500, 510, 495, 505, 505, 503, 100000, 505, 1000, 41880, 41.88\n"
)

NOT_AVAILABLE_HTML = "<!DOCTYPE html><html><body>404</body></html>"


def test_parse_old_format_keeps_only_equity_series():
    df = parse_price_csv(OLD_FORMAT_CSV, date(2016, 1, 4))
    assert df["symbol"].to_list() == ["20MICRONS"]
    row = df.row(0, named=True)
    assert row["close"] == 35.9
    assert row["volume"] == 258669
    assert row["date"] == date(2016, 1, 4)


def test_parse_udiff_format_filters_cm_segment_and_equity_series():
    df = parse_price_csv(UDIFF_FORMAT_CSV, date(2026, 10, 16))
    assert df["symbol"].to_list() == ["TATAMOTORS"]
    row = df.row(0, named=True)
    assert row["close"] == 505
    assert row["volume"] == 100000


def test_parse_price_csv_raises_when_file_is_html_error_page():
    with pytest.raises(BhavcopyUnavailable):
        parse_price_csv(NOT_AVAILABLE_HTML, date(2026, 10, 16))


def test_parse_delivery_csv_strips_header_whitespace():
    df = parse_delivery_csv(DELIVERY_CSV)
    assert df["symbol"].to_list() == ["TATAMOTORS"]
    assert df["delivery_pct"].to_list() == [41.88]


def test_parse_delivery_csv_returns_none_when_unavailable():
    assert parse_delivery_csv(NOT_AVAILABLE_HTML) is None


def _fetcher_whose_download_answers(status_code):
    import requests

    from engine.bhavcopy import NSEBhavcopyFetcher

    class Archives:
        def bhavcopy_raw(self, day):
            response = requests.Response()
            response.status_code = status_code
            raise requests.HTTPError(f"{status_code} error", response=response)

    fetcher = NSEBhavcopyFetcher.__new__(NSEBhavcopyFetcher)  # skip building the real NSE client
    fetcher._archives, fetcher._with_delivery = Archives(), False
    return fetcher


def test_a_404_for_a_day_means_no_file_for_that_day():
    import pytest as _pytest

    from engine.bhavcopy import BhavcopyUnavailable

    with _pytest.raises(BhavcopyUnavailable):
        _fetcher_whose_download_answers(404).fetch_prices(date(2024, 12, 25))


def test_other_http_errors_are_not_mistaken_for_a_holiday():
    import pytest as _pytest
    import requests

    with _pytest.raises(requests.HTTPError):
        _fetcher_whose_download_answers(403).fetch_prices(date(2024, 12, 26))

from datetime import date

from engine.financial_results import parse_financial_result


def _xbrl(facts: dict[str, tuple[str, str]]) -> str:
    """Builds a minimal XBRL document with one in-capmkt fact per entry.
    `facts` maps tag -> (contextRef, value)."""
    body = "".join(
        f'<in-capmkt:{tag} contextRef="{ctx}">{value}</in-capmkt:{tag}>' for tag, (ctx, value) in facts.items()
    )
    return f'<xbrli:xbrl xmlns:in-capmkt="x">{body}</xbrli:xbrl>'


def test_parse_full_filing_with_balance_sheet():
    xml = _xbrl(
        {
            "RevenueFromOperations": ("OneD", "731880000000"),
            "ProfitBeforeTax": ("OneD", "186380000000"),
            "FinanceCosts": ("OneD", "2520000000"),
            "ProfitLossForPeriod": ("OneD", "139340000000"),
            "BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations": ("OneD", "38.37"),
            "Equity": ("OneI", "1199940000000"),
            "EquityShareCapital": ("OneI", "3620000000"),
            "FaceValueOfEquityShareCapital": ("OneI", "1"),
            "BorrowingsCurrent": ("OneI", "0"),
            "BorrowingsNoncurrent": ("OneI", "0"),
        }
    )

    result = parse_financial_result(xml, "TCS", date(2026, 9, 30), date(2026, 10, 8), consolidated=True)

    assert result.sales == 731880000000.0
    assert result.operating_profit == 186380000000.0 + 2520000000.0
    assert result.net_profit == 139340000000.0
    assert result.eps == 38.37
    assert result.equity == 1199940000000.0
    assert result.borrowings == 0.0
    assert result.shares_outstanding == 3620000000  # EquityShareCapital / FaceValue = 3,620,000,000 / 1


def test_parse_prefers_owners_profit_over_total_period_profit():
    xml = _xbrl(
        {
            "ProfitLossForPeriod": ("OneD", "1000"),
            "ProfitOrLossAttributableToOwnersOfParent": ("OneD", "900"),  # excludes minority interest
        }
    )
    result = parse_financial_result(xml, "X", date(2026, 9, 30), date(2026, 10, 8), consolidated=True)
    assert result.net_profit == 900.0


def test_parse_q1_q3_filing_without_balance_sheet_leaves_fields_none():
    # Verified against real INFY/RELIANCE Q1 filings: no Equity/Borrowings/
    # EquityShareCapital tags at all -- only the alternate share-capital tag.
    xml = _xbrl(
        {
            "RevenueFromOperations": ("OneD", "482110000000"),
            "ProfitLossForPeriod": ("OneD", "77750000000"),
            "PaidUpValueOfEquityShareCapital": ("OneD", "20250000000"),
            "FaceValueOfEquityShareCapital": ("OneD", "5"),
        }
    )
    result = parse_financial_result(xml, "INFY", date(2026, 6, 30), date(2026, 7, 23), consolidated=True)

    assert result.sales == 482110000000.0
    assert result.net_profit == 77750000000.0
    assert result.equity is None
    assert result.borrowings is None
    assert result.operating_profit is None  # no ProfitBeforeTax reported
    assert result.shares_outstanding == 4050000000  # 20,250,000,000 / 5, via the fallback tag


def test_parse_missing_profit_before_tax_leaves_operating_profit_none():
    xml = _xbrl({"FinanceCosts": ("OneD", "100")})
    result = parse_financial_result(xml, "X", date(2026, 9, 30), date(2026, 10, 8), consolidated=False)
    assert result.operating_profit is None

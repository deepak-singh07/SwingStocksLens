from engine.xbrl import extract_fact, extract_facts

SAMPLE_XML = (
    '<xbrli:xbrl xmlns:in-capmkt="http://example.com">'
    '<in-capmkt:RevenueFromOperations contextRef="OneD">731880000000</in-capmkt:RevenueFromOperations>'
    '<in-capmkt:RevenueFromOperations contextRef="FourD">1454630000000</in-capmkt:RevenueFromOperations>'
    '<in-capmkt:SomeTextField contextRef="OneD">not a number</in-capmkt:SomeTextField>'
    "</xbrli:xbrl>"
)


def test_extract_facts_returns_all_contexts_for_a_tag():
    facts = extract_facts(SAMPLE_XML, "RevenueFromOperations")
    assert facts == {"OneD": 731880000000.0, "FourD": 1454630000000.0}


def test_extract_fact_returns_single_context_value():
    assert extract_fact(SAMPLE_XML, "RevenueFromOperations", "OneD") == 731880000000.0


def test_extract_fact_returns_none_for_missing_tag():
    assert extract_fact(SAMPLE_XML, "DoesNotExist", "OneD") is None


def test_extract_fact_returns_none_for_missing_context():
    assert extract_fact(SAMPLE_XML, "RevenueFromOperations", "OneI") is None


def test_extract_facts_skips_non_numeric_values():
    facts = extract_facts(SAMPLE_XML, "SomeTextField")
    assert facts == {}

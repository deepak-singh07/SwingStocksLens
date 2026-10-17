from engine.shareholding import _to_float


def test_to_float_parses_numeric_string():
    assert _to_float("71.77") == 71.77


def test_to_float_handles_nse_placeholder_dash():
    assert _to_float("-") is None


def test_to_float_handles_none_and_empty_string():
    assert _to_float(None) is None
    assert _to_float("") is None


def test_to_float_handles_garbage():
    assert _to_float("n/a") is None

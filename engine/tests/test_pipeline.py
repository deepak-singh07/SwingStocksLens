import re
from datetime import date, timedelta

import pytest

from engine.announcements import AnnouncementRecord, EvidenceStore
from engine.llm import AllProvidersFailed, Attempt, LLMResult
from engine.pipeline import (
    N3_SYSTEM, PASS_SCORE, build_aliases, check_grounding, compress_aliases, expand_aliases, fit_to_budget, humanize,
    plan_levels, run_research, score_from_parts, shown_id,
)

from test_announcements import FakeEmbedding

START = date(2026, 3, 1)


# ---------- pure helpers ----------


def test_fit_to_budget_drops_lowest_ranked_first_and_reports_how_many():
    items = ["a" * 300, "b" * 300, "c" * 300]
    kept, dropped = fit_to_budget(items, lambda xs: "".join(xs), budget=150)
    assert kept == ["a" * 300] and dropped == 2  # always keeps at least one
    kept, dropped = fit_to_budget(items, lambda xs: "".join(xs), budget=10_000)
    assert kept == items and dropped == 0


def test_grounding_accepts_real_ids_and_flags_made_up_ones():
    valid = {"M:AAA:pe", "E:AAA:2026-03-01:1"}
    ok = check_grounding("## Why\nThe P/E is low against peers in this sector today. [M:AAA:pe]", valid)
    assert ok.ok and ok.cited == ["M:AAA:pe"] and ok.uncited_sentences == 0
    bad = check_grounding("The company won a large new order recently. [E:AAA:2099-01-01:9]", valid)
    assert not bad.ok and bad.invalid == ["E:AAA:2099-01-01:9"]


def test_grounding_fails_with_no_citations_and_counts_uncited_sentences():
    g = check_grounding("The stock looks strong and could rise a lot soon.", {"M:AAA:pe"})
    assert not g.ok and g.uncited_sentences == 1


def test_score_clamps_parts_and_zeroes_evidence_when_grounding_fails():
    good = check_grounding("A claim made with some words here. [M:AAA:pe]", {"M:AAA:pe"})
    total, parts = score_from_parts({"evidence": 99, "logic": 25, "plan": 20, "check": 10, "risks": 10}, good)
    assert parts["evidence"] == 35 and total == 100
    bad = check_grounding("A claim made with some words here. [M:AAA:nope]", {"M:AAA:pe"})
    total, parts = score_from_parts({"evidence": 35, "logic": 25, "plan": 20, "check": 10, "risks": 10}, bad)
    assert parts["evidence"] == 0 and total == 65


def test_plan_levels_come_from_code():
    assert plan_levels(200.0, "swing") == {"entry": 200.0, "target": 220.0, "stop": 190.0, "window_days": 30}
    assert plan_levels(100.0, "recovery")["window_days"] == 60


# ---------- full pipeline with a fake model ----------


def _used(step, provider="gemini"):
    reason = [Attempt("gemini", "gemini-flash-latest", "rate_limit")] if provider == "mistral" else []
    return LLMResult("", provider, f"{provider}-model", attempts=reason + [Attempt(provider, f"{provider}-model", "ok")])


class FakeLLM:
    """Scripted stand-in for Claude. `notes` maps symbol -> list of drafts
    (one per attempt); `declined` raises LLMRefused for those symbols."""

    def __init__(self, notes, rank=None, declined=(), judge=None, unjudgeable=()):
        self.notes, self.rank, self.declined = notes, rank, set(declined)
        self.unjudgeable = set(unjudgeable)
        self.judge = judge or (lambda symbol, text: dict(evidence=35, logic=25, plan=20, check=10, risks=10))
        self.write_calls: dict[str, list[str]] = {}
        self.models: list[str] = []

    def complete_json(self, *, step, system, user, schema):
        self.models.append(step)
        if "summaries" in schema["properties"]:
            symbols = re.findall(r"^## (\w+)", user, re.M)
            return {"summaries": [{"symbol": s, "lines": ["a", "b", "c"]} for s in symbols]}, _used(step)
        if "picks" in schema["properties"]:
            symbols = re.findall(r"^(\w+): ", user, re.M)
            order = self.rank if self.rank is not None else symbols
            return {"picks": [{"symbol": s, "reason": f"{s} looks good"} for s in order]}, _used(step)
        blocks = re.findall(r"### (\w+)\nNOTE:\n(.*?)\n\nCODE CHECK", user, re.S)
        if any(s in self.unjudgeable for s, _ in blocks):
            raise AllProvidersFailed(step, [Attempt("gemini", "m", "rate_limit")])
        return {"verdicts": [{"symbol": s, **self.judge(s, t), "unsupported": []} for s, t in blocks]}, _used(step)

    def stream_text(self, *, step, system, user, on_text):
        self.models.append(step)
        symbol = re.search(r"^## (\w+)", user, re.M).group(1)
        if symbol in self.declined:
            raise AllProvidersFailed(step, [Attempt("gemini", "m", "rate_limit")])
        self.write_calls.setdefault(symbol, []).append(user)
        drafts = self.notes[symbol]
        text = drafts[min(len(self.write_calls[symbol]) - 1, len(drafts) - 1)]
        for piece in text.split(" "):
            on_text(piece + " ")
        return text, _used(step, "mistral" if symbol == "BBB" else "gemini")


def _seed(con, symbol, closes, sector=None):
    con.execute("INSERT INTO stocks (symbol, sector) VALUES (?, ?) ON CONFLICT DO NOTHING", [symbol, sector])
    con.executemany(
        "INSERT INTO daily_prices (symbol, date, open, high, low, close, volume) VALUES (?,?,?,?,?,?,?)",
        [[symbol, START + timedelta(days=i), c, c, c, c, 1000] for i, c in enumerate(closes)],
    )


@pytest.fixture
def world(con, tmp_path):
    closes = [100.0] * 25 + [110.0]
    for s, sector in (("AAA", "IT"), ("BBB", "IT"), ("CCC", None)):
        _seed(con, s, closes, sector)
    store = EvidenceStore(tmp_path / "chroma", embedding_function=FakeEmbedding())
    as_of = START + timedelta(days=25)
    store.add([AnnouncementRecord("1", "AAA", as_of, "Financial Results", "Profit rose sharply.", None)])
    return con, store, as_of


def _good(symbol):
    return f"## Why it could move 10-20%\nPrice closed well above its recent range this week. [M:{symbol}:close]\n"


def test_end_to_end_ranks_writes_judges_and_adds_code_levels(world):
    con, store, as_of = world
    llm = FakeLLM({s: [_good(s)] for s in ("AAA", "BBB", "CCC")}, rank=["BBB", "FAKE", "AAA", "BBB"])
    events = []
    result = run_research(con, store, llm, "swing", as_of, {"AAA": 2, "BBB": 1, "CCC": 1}, emit=events.append)

    symbols = [p["symbol"] for p in result["picks"]]
    assert symbols[:2] == ["BBB", "AAA"]  # model's order kept; made-up FAKE and the repeat dropped
    assert "FAKE" not in symbols and len(set(symbols)) == len(symbols)
    first = result["picks"][0]
    assert (first["entry"], first["target"], first["stop"], first["window_days"]) == (110.0, 121.0, 104.5, 30)
    assert first["judge_score"] == 100 and not first["low_confidence"]
    assert result["themes"] == {"IT": ["AAA", "BBB"]}
    assert any(e["event"] == "text" and e["symbol"] == "BBB" for e in events)
    # each pipeline step is its own call; the judge never shares a call with the write-up
    assert llm.models[:2] == ["n1_summary", "n2_rank"] and llm.models[-1] == "n4_judge"
    assert llm.models.count("n3_writeup") == 3 and llm.models.count("n4_judge") == 3  # one call per note
    # who answered is stored with each pick and announced in pick_ready
    assert (first["provider"], first["model"], first["fallback_reason"]) == ("mistral", "mistral-model", "gemini rate limit")
    assert (first["judge_provider"], first["judge_model"]) == ("gemini", "gemini-model")
    assert result["models"]["n1_summary"]["provider"] == "gemini"
    ready = {e["symbol"]: e for e in events if e["event"] == "pick_ready"}
    assert ready["BBB"]["provider"] == "mistral" and ready["BBB"]["fallback_reason"] == "gemini rate limit"
    assert ready["AAA"]["fallback_reason"] is None
    # the finished pick rides along so the app can save it the moment it is ready
    assert ready["BBB"]["pick"]["entry"] == 110.0 and ready["BBB"]["pick"]["claims"][0]["ids"] == ["M:BBB:close"]
    assert ready["BBB"]["pick"]["claims"][0]["values"] == {"M:BBB:close": 110.0}


def test_weak_note_is_rewritten_once_with_feedback_then_passes(world):
    con, store, as_of = world
    bad = "The company won a big order recently from a customer. [E:BBB:2099-01-01:1]\n"
    llm = FakeLLM({"AAA": [_good("AAA")], "BBB": [bad, _good("BBB")], "CCC": [_good("CCC")]}, rank=["AAA", "BBB", "CCC"])
    events = []
    result = run_research(con, store, llm, "swing", as_of, {"AAA": 1, "BBB": 1, "CCC": 1}, emit=events.append)

    assert len(llm.write_calls["BBB"]) == 2 and len(llm.write_calls["AAA"]) == 1
    assert "E:BBB:2099-01-01:1" in llm.write_calls["BBB"][1]  # feedback names the made-up id
    assert any(e["event"] == "pick_restart" and e["symbol"] == "BBB" for e in events)
    bbb = next(p for p in result["picks"] if p["symbol"] == "BBB")
    assert bbb["judge_score"] == 100 and not bbb["low_confidence"] and bbb["invalid_citations"] == []


def test_note_that_stays_weak_after_one_retry_is_saved_as_low_confidence(world):
    con, store, as_of = world
    bad = "The company won a big order recently from a customer. [E:BBB:2099-01-01:1]\n"
    llm = FakeLLM({s: [bad if s == "BBB" else _good(s)] for s in ("AAA", "BBB", "CCC")}, rank=["AAA", "BBB", "CCC"])
    result = run_research(con, store, llm, "swing", as_of, {"AAA": 1, "BBB": 1, "CCC": 1})

    assert len(llm.write_calls["BBB"]) == 2  # exactly one retry, never more
    bbb = next(p for p in result["picks"] if p["symbol"] == "BBB")
    assert bbb["low_confidence"] and bbb["judge_score"] < PASS_SCORE + 40
    assert bbb["invalid_citations"] == ["E:BBB:2099-01-01:1"]
    assert bbb["score_parts"]["evidence"] == 0  # made-up id -> zero for grounding


def test_declined_note_is_low_confidence_and_not_retried(world):
    con, store, as_of = world
    llm = FakeLLM({s: [_good(s)] for s in ("AAA", "BBB", "CCC")}, rank=["AAA", "BBB", "CCC"], declined=["CCC"])
    result = run_research(con, store, llm, "swing", as_of, {"AAA": 1, "BBB": 1, "CCC": 1})
    ccc = next(p for p in result["picks"] if p["symbol"] == "CCC")
    assert ccc["low_confidence"] and ccc["note"] == "" and "declined" in ccc["judge_note"]
    assert "CCC" not in llm.write_calls


def test_note_the_judge_could_not_score_is_kept_as_unjudged_not_a_failed_run(world):
    con, store, as_of = world
    llm = FakeLLM({s: [_good(s)] for s in ("AAA", "BBB", "CCC")}, rank=["AAA", "BBB", "CCC"], unjudgeable=["BBB"])
    events = []
    result = run_research(con, store, llm, "swing", as_of, {"AAA": 1, "BBB": 1, "CCC": 1}, emit=events.append)

    bbb = next(p for p in result["picks"] if p["symbol"] == "BBB")
    assert bbb["judge_score"] is None and bbb["low_confidence"] and "Not judged" in bbb["judge_note"]
    assert bbb["note"] and bbb["judge_provider"] is None  # the note itself is kept
    assert len(llm.write_calls["BBB"]) == 1  # not sent back to the writer
    assert any(e["event"] == "judge_failed" and e["symbol"] == "BBB" for e in events)
    others = [p for p in result["picks"] if p["symbol"] != "BBB"]
    assert all(p["judge_score"] == 100 for p in others)  # one failure costs one score


def test_fired_signals_are_listed_by_code_even_if_the_note_ignores_them(world):
    con, store, as_of = world
    llm = FakeLLM({s: [_good(s)] for s in ("AAA", "BBB", "CCC")})
    result = run_research(con, store, llm, "swing", as_of, {"AAA": 2, "BBB": 1, "CCC": 1})
    aaa = next(p for p in result["picks"] if p["symbol"] == "AAA")
    names = [s["name"] for s in aaa["signals"]]
    assert "MULTI_QUERY_HIT" in names and "NEAR_ATH" in names
    assert "MULTI_QUERY_HIT" not in _good("AAA")


def test_stocks_without_a_price_on_the_date_are_skipped_with_a_note(world):
    con, store, as_of = world
    con.execute("INSERT INTO stocks (symbol) VALUES ('GONE')")
    llm = FakeLLM({s: [_good(s)] for s in ("AAA", "BBB", "CCC")})
    result = run_research(con, store, llm, "swing", as_of, {"AAA": 1, "BBB": 1, "CCC": 1, "GONE": 1})
    assert "GONE" not in [p["symbol"] for p in result["picks"]]
    assert any("1 shortlisted stock(s) had no price" in n for n in result["notes"])


def test_empty_shortlist_does_not_call_the_model(world):
    con, store, as_of = world
    llm = FakeLLM({})
    assert run_research(con, store, llm, "swing", as_of, {})["picks"] == []
    assert llm.models == []


def test_max_picks_limits_a_resumed_run(world):
    con, store, as_of = world
    llm = FakeLLM({s: [_good(s)] for s in ("AAA", "BBB", "CCC")})
    result = run_research(con, store, llm, "swing", as_of, {"AAA": 1, "BBB": 1, "CCC": 1}, max_picks=2)
    assert len(result["picks"]) == 2


def test_similar_past_cases_reach_the_write_up_prompt(world, tmp_path):
    from engine.cases import CaseStore

    con, store, as_of = world
    cases = CaseStore(tmp_path / "cases", embedding_function=FakeEmbedding())
    cases.update([dict(pick_id="9", mode="swing", sector="IT", signals=[], judge_score=80, status="loss",
                       end_return_pct=-5.0)])
    llm = FakeLLM({s: [_good(s)] for s in ("AAA", "BBB", "CCC")})
    run_research(con, store, llm, "swing", as_of, {"AAA": 1, "BBB": 1, "CCC": 1}, case_store=cases)
    assert "Similar past picks" in llm.write_calls["AAA"][0] and "loss (case score 68" in llm.write_calls["AAA"][0]


# ---------- short citation ids ----------


def test_alias_helpers_round_trip_and_unknown_aliases_become_invalid_ids():
    stock = {"features": {"close": 110.0, "pe": None, "return_1m_pct": 5.0},
             "evidence": [{"id": "E:AAA:2026-10-29:1", "date": "2026-10-29", "type": "Results", "text": "x"}],
             "peer_events": ["E:BBB:2026-10-30:2"], "events_near_move_start": ["E:AAA:2026-10-29:1"]}
    a = build_aliases("AAA", stock)
    # blank measurements get no alias; an announcement listed twice gets one
    assert a.full == {"m1": "M:AAA:close", "m2": "M:AAA:return_1m_pct", "e1": "E:AAA:2026-10-29:1", "e2": "E:BBB:2026-10-30:2"}

    text = "Up well. [m1][m2] News. [e2]"
    full = expand_aliases(text, a, "AAA")
    assert full == "Up well. [M:AAA:close][M:AAA:return_1m_pct] News. [E:BBB:2026-10-30:2]"
    assert compress_aliases(full, a) == text
    assert expand_aliases("x [M:AAA:close]", a, "AAA") == "x [M:AAA:close]"  # a full id passes through
    assert expand_aliases("x [m99]", a, "AAA") == "x [M:AAA:?m99]"  # an alias the stock lacks cannot be a real id
    assert humanize("[m2] is stale and e2 is not shown", a) == "return_1m_pct is stale and BBB 2026-10-30 is not shown"
    assert shown_id("M:AAA:?m99") == "m99" and shown_id("E:AAA:2099-01-01:9") == "E:AAA:2099-01-01:9"


class AliasLLM(FakeLLM):
    """Writes its notes with the short id the prompt gave `close` ({close} in a draft)."""

    def __init__(self, drafts, **kw):
        super().__init__({}, **kw)
        self.drafts, self.judge_inputs = drafts, []

    def complete_json(self, *, step, system, user, schema):
        if "verdicts" in schema["properties"]:
            self.judge_inputs.append(user)
        return super().complete_json(step=step, system=system, user=user, schema=schema)

    def stream_text(self, *, step, system, user, on_text):
        self.models.append(step)
        symbol = re.search(r"^## (\w+)", user, re.M).group(1)
        calls = self.write_calls.setdefault(symbol, [])
        calls.append(user)
        alias = re.search(r"\[(m\d+)\] close = ", user).group(1)
        drafts = self.drafts[symbol]
        text = drafts[min(len(calls) - 1, len(drafts) - 1)].replace("{close}", alias)
        on_text(text)
        return text, _used(step)


GOOD_SHORT = "## Why it could move 10-20%\nPrice closed well above its recent range this week. [{close}]\n"


def test_the_model_cites_with_short_ids_and_everything_after_sees_full_ids(world):
    con, store, as_of = world
    llm = AliasLLM({s: [GOOD_SHORT] for s in ("AAA", "BBB", "CCC")}, rank=["AAA", "BBB", "CCC"])
    result = run_research(con, store, llm, "swing", as_of, {"AAA": 1, "BBB": 1, "CCC": 1})

    prompt = llm.write_calls["AAA"][0]
    assert "[M:AAA:" not in prompt and "E:AAA:" not in prompt  # the writer is shown aliases only
    assert re.search(r"\[m\d+\] close = 110.0", prompt) and re.search(r"\[e1\] \(", prompt)
    assert "[m3]" in N3_SYSTEM and "300 words" in N3_SYSTEM  # the short form and the length limit are asked for

    pick = next(p for p in result["picks"] if p["symbol"] == "AAA")
    assert "[M:AAA:close]" in pick["note"] and pick["claims"][0]["ids"] == ["M:AAA:close"]
    assert pick["claims"][0]["values"] == {"M:AAA:close": 110.0}
    assert pick["invalid_citations"] == [] and pick["judge_score"] == 100

    judged = next(x for x in llm.judge_inputs if "### AAA" in x)
    assert "M:AAA:" not in judged and re.search(r"\[m\d+\]", judged)  # the judge reads aliases and alias-keyed values
    # ...but is still told what each cited value is, so it can check a claim against the right measurement
    assert re.search(r'"m\d+": "close = 110.0"', judged)


def test_an_alias_the_stock_does_not_have_is_a_made_up_citation_and_the_rewrite_is_told_so(world):
    con, store, as_of = world
    bad = "The company won a big order recently from a customer. [m999]\n"
    llm = AliasLLM({"AAA": [bad, GOOD_SHORT], "BBB": [GOOD_SHORT], "CCC": [GOOD_SHORT]}, rank=["AAA", "BBB", "CCC"])
    result = run_research(con, store, llm, "swing", as_of, {"AAA": 1, "BBB": 1, "CCC": 1})

    assert len(llm.write_calls["AAA"]) == 2
    assert "cited ids that do not exist: m999" in llm.write_calls["AAA"][1] and "?m999" not in llm.write_calls["AAA"][1]
    aaa = next(p for p in result["picks"] if p["symbol"] == "AAA")
    assert aaa["invalid_citations"] == [] and not aaa["low_confidence"]


# ---------- the short-ids switch ----------


class RecordingLLM(FakeLLM):
    """A FakeLLM that also keeps the write-up's system prompt and what the judge was shown."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.systems, self.judge_inputs = [], []

    def complete_json(self, *, step, system, user, schema):
        if "verdicts" in schema["properties"]:
            self.judge_inputs.append(user)
        return super().complete_json(step=step, system=system, user=user, schema=schema)

    def stream_text(self, *, step, system, user, on_text):
        self.systems.append(system)
        return super().stream_text(step=step, system=system, user=user, on_text=on_text)


def test_with_the_switch_off_the_model_sees_and_writes_full_ids_as_before(world):
    from engine.pipeline import n3_system

    con, store, as_of = world
    llm = RecordingLLM({s: [_good(s)] for s in ("AAA", "BBB", "CCC")}, rank=["AAA", "BBB", "CCC"])
    result = run_research(con, store, llm, "swing", as_of, {"AAA": 1, "BBB": 1, "CCC": 1}, short_ids=False)

    prompt = llm.write_calls["AAA"][0]
    assert "[M:AAA:close] close = 110.0" in prompt and not re.search(r"\[m\d+\]", prompt)
    assert "[M:ABC:pe]" in llm.systems[0] and "[m3]" not in llm.systems[0]
    assert llm.systems[0] == n3_system(False) and "300 words" in llm.systems[0]

    pick = next(p for p in result["picks"] if p["symbol"] == "AAA")
    assert pick["claims"][0]["ids"] == ["M:AAA:close"] and pick["invalid_citations"] == [] and pick["judge_score"] == 100
    judged = next(x for x in llm.judge_inputs if "### AAA" in x)
    assert "[M:AAA:close]" in judged and '"M:AAA:close": 110.0' in judged  # the id is the key, so no name is added


def test_the_setting_defaults_to_short_ids_and_can_be_turned_off(monkeypatch):
    from engine.config import Settings

    assert Settings().short_citation_ids is True
    monkeypatch.setenv("ENGINE_SHORT_CITATION_IDS", "false")
    assert Settings().short_citation_ids is False

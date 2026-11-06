import asyncio
import logging

import pytest
from langchain_core.messages import AIMessageChunk, HumanMessage

from engine.llm import (
    AllProvidersFailed, ConfigError, LLMConfig, ProviderRegistry, Router, build_chat_model, load_config, parse_json,
)
from engine.llm.router import classify

MSG = [HumanMessage("hi")]


class HttpError(Exception):
    def __init__(self, status, text="boom"):
        super().__init__(text)
        self.status_code = status


class FakeChat:
    """Scripted chat model: `script` is a list of outcomes, one per call —
    a string (the answer), an Exception (raised), or ("stream", [chunks], Exception)
    to fail partway through a stream."""

    def __init__(self, script):
        self.script = script
        self.calls = 0

    def _next(self):
        item = self.script[min(self.calls, len(self.script) - 1)]
        self.calls += 1
        return item

    async def ainvoke(self, messages):
        item = self._next()
        if isinstance(item, Exception):
            raise item
        return AIMessageChunk(content=item, usage_metadata={"input_tokens": 5, "output_tokens": 7, "total_tokens": 12})

    async def astream(self, messages):
        item = self._next()
        if isinstance(item, tuple):
            _, chunks, error = item
            for c in chunks:
                yield AIMessageChunk(content=c)
            raise error
        if isinstance(item, Exception):
            raise item
        for word in item.split(" "):
            yield AIMessageChunk(content=word + " ")


def make_config(**over):
    steps = {s: {"chain": ["gemini:g1", "mistral:m1", "groq:q1"], "temperature": 0} for s in
             ("n1_summary", "n2_rank", "n3_writeup", "n4_judge")}
    base = dict(steps=steps, retries_per_provider=2, backoff_base_seconds=2, timeout_seconds=5)
    base.update(over)
    return LLMConfig.model_validate(base)


ENV = {"GEMINI_API_KEY": "gem-secret-key", "GROQ_API_KEY": "groq-secret-key", "MISTRAL_API_KEY": "mis-secret-key",
       "DEEPSEEK_API_KEY": "ds-secret-key"}


def make_router(scripts, config=None, env=None):
    """scripts: provider -> list of outcomes. Returns (router, chats, sleeps)."""
    chats = {p: FakeChat(s) for p, s in scripts.items()}
    sleeps = []

    async def sleep(seconds):
        sleeps.append(seconds)

    registry = ProviderRegistry(env=dict(ENV if env is None else env), ollama_probe=lambda url: False)
    router = Router(config or make_config(), registry, sleep=sleep, build=lambda p, m, t, temp, e, mt, th: chats[p])
    return router, chats, sleeps


def run(router, step="n2_rank", **kw):
    return asyncio.run(router.call_step(step, MSG, **kw))


# ---------- config ----------


def test_default_config_file_is_valid():
    cfg = load_config(env={})
    assert all(step.max_tokens >= 4096 for step in cfg.steps.values())
    assert cfg.mode == "live" and cfg.chain_for("n1_summary")[0] == ("deepseek", "deepseek-flash")
    assert cfg.steps["n3_writeup"].temperature == 0.3 and cfg.steps["n4_judge"].temperature == 0
    # Cheap model for the bulk steps, a different and stronger one as the judge, free providers behind them.
    assert cfg.chain_for("n3_writeup")[0] == ("deepseek", "deepseek-flash")
    assert cfg.chain_for("n4_judge")[:2] == [("deepseek", "deepseek-v4-pro"), ("deepseek", "deepseek-flash")]
    assert all(("groq", "openai/gpt-oss-120b") in cfg.chain_for(step) for step in ("n2_rank", "n3_writeup", "n4_judge"))
    assert not any(step.thinking for step in cfg.steps.values())  # DeepSeek's thinking is billed as output


def test_llm_mode_env_overrides_and_offline_uses_the_offline_model():
    cfg = load_config(env={"LLM_MODE": "offline"})
    assert cfg.mode == "offline" and cfg.chain_for("n2_rank") == [("ollama", "llama3.1")]


def test_bad_config_fails_with_a_clear_message(tmp_path):
    bad = tmp_path / "llm.yaml"
    bad.write_text("mode: live\nsteps:\n  n1_summary: {chain: ['openai:gpt-4']}\n", encoding="utf-8")
    with pytest.raises(ConfigError) as e:
        load_config(bad, env={})
    assert "unknown provider 'openai'" in str(e.value)
    bad.write_text("mode: live\nsteps:\n  n1_summary: {chain: ['groq:x']}\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="steps is missing: n2_rank"):
        load_config(bad, env={})
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.yaml", env={})
    with pytest.raises(ConfigError, match="mode"):
        load_config(env={"LLM_MODE": "turbo"})


def test_ollama_tags_with_colons_stay_whole():
    cfg = make_config(offline_model="ollama:llama3.1:8b")
    assert cfg.chain_for("n1_summary")[0] == ("gemini", "g1")
    from engine.llm.config import parse_entry

    assert parse_entry("ollama:llama3.1:8b") == ("ollama", "llama3.1:8b")


# ---------- providers ----------


def test_missing_key_disables_that_provider_with_one_warning_and_never_logs_values(caplog):
    with caplog.at_level(logging.WARNING, logger="engine.llm"):
        reg = ProviderRegistry(env={"GEMINI_API_KEY": "gem-secret-key"}, ollama_probe=lambda url: False)
    assert reg.status["gemini"] == "enabled" and reg.status["groq"] == "disabled (no key)"
    assert reg.status["mistral"] == "disabled (no key)" and reg.status["ollama"] == "disabled (not running)"
    text = caplog.text
    assert "No GROQ_API_KEY: Groq disabled" in text and text.count("Groq disabled") == 1
    assert "gem-secret-key" not in text


def test_every_provider_class_builds_without_network():
    env = {**ENV, "OLLAMA_BASE_URL": "http://localhost:11434"}
    names = {p: type(build_chat_model(p, m, 10, 0.3, env)).__name__ for p, m in
             (("deepseek", "deepseek-flash"), ("gemini", "gemini-flash-latest"), ("groq", "openai/gpt-oss-20b"),
              ("mistral", "mistral-small-latest"), ("ollama", "llama3.1"))}
    assert names == {"deepseek": "ChatDeepSeek", "gemini": "ChatGoogleGenerativeAI", "groq": "ChatGroq",
                     "mistral": "ChatMistralAI", "ollama": "ChatOllama"}


def test_deepseek_thinking_is_off_unless_a_step_turns_it_on_and_the_key_is_not_in_the_repr():
    env = {"DEEPSEEK_API_KEY": "ds-secret-key"}
    off = build_chat_model("deepseek", "deepseek-flash", 10, 0, env, 4096)
    on = build_chat_model("deepseek", "deepseek-flash", 10, 0, env, 4096, True)
    assert off.extra_body == {"thinking": {"type": "disabled"}}
    assert on.extra_body == {"thinking": {"type": "enabled"}}
    assert off.api_base == "https://api.deepseek.com"
    assert "ds-secret-key" not in repr(off) and "ds-secret-key" not in str(off.openai_api_key)


def test_deepseek_without_a_key_is_disabled_and_its_key_is_scrubbed_from_errors():
    reg = ProviderRegistry(env={"DEEPSEEK_API_KEY": "  "}, ollama_probe=lambda url: False)
    assert reg.status["deepseek"] == "disabled (no key)"
    reg = ProviderRegistry(env={"DEEPSEEK_API_KEY": "ds-secret-key"}, ollama_probe=lambda url: False)
    assert reg.status["deepseek"] == "enabled" and "ds-secret-key" in reg.secrets()


def test_deepseek_insufficient_balance_is_treated_like_a_rejected_key():
    assert classify(HttpError(402, "Insufficient Balance")) == "auth"
    assert classify(HttpError(429, "rate limit")) == "rate_limit"
    assert classify(HttpError(503, "server overloaded")) == "server_error"


# ---------- router rules ----------


def test_first_provider_answers_and_reports_tokens():
    router, chats, sleeps = make_router({"gemini": ["hello"]})
    r = run(router)
    assert (r.text, r.provider, r.model, r.input_tokens, r.output_tokens) == ("hello", "gemini", "g1", 5, 7)
    assert r.fallback_reason is None and sleeps == []


def test_rate_limit_moves_on_immediately_without_retrying():
    router, chats, sleeps = make_router({"gemini": [HttpError(429)], "mistral": ["from mistral"]})
    r = run(router)
    assert r.provider == "mistral" and chats["gemini"].calls == 1 and sleeps == []
    assert r.fallback_reason == "gemini rate limit"


def test_server_error_is_retried_with_exponential_backoff_then_next_provider():
    router, chats, sleeps = make_router({"gemini": [HttpError(503)], "mistral": ["ok"]})
    r = run(router)
    assert chats["gemini"].calls == 3 and sleeps == [2, 4]  # first try + 2 retries
    assert r.provider == "mistral" and r.fallback_reason == "gemini server error"


def test_a_retry_that_succeeds_stays_on_the_same_provider():
    router, chats, sleeps = make_router({"gemini": [TimeoutError("slow"), "second time"]})
    r = run(router)
    assert r.provider == "gemini" and r.text == "second time" and sleeps == [2]


def test_auth_error_disables_the_provider_for_the_rest_of_the_process():
    router, chats, sleeps = make_router({"gemini": [HttpError(401, "bad")], "mistral": ["ok"]})
    assert run(router).provider == "mistral"
    assert router.registry.status["gemini"] == "disabled (auth failed)" and chats["gemini"].calls == 1
    assert run(router).provider == "mistral" and chats["gemini"].calls == 1  # never asked again


def test_gemini_style_invalid_key_message_counts_as_auth():
    assert classify(HttpError(400, "API key not valid. Please pass a valid API key.")) == "auth"


def test_disabled_providers_are_skipped():
    router, chats, _ = make_router({"gemini": ["no"], "mistral": ["from mistral"]}, env={"MISTRAL_API_KEY": "k"})
    r = run(router)
    assert r.provider == "mistral" and chats["gemini"].calls == 0


def test_all_failing_raises_with_every_attempt_listed():
    router, _, sleeps = make_router({"gemini": [HttpError(429)], "mistral": [HttpError(429)], "groq": [HttpError(500)]},
                                    config=make_config(rate_limit_max_wait_seconds=0))
    with pytest.raises(AllProvidersFailed) as e:
        run(router)
    assert e.value.step == "n2_rank"
    assert [(a.provider, a.outcome) for a in e.value.attempts] == [
        ("gemini", "rate_limit"), ("mistral", "rate_limit"), ("groq", "server_error"), ("groq", "server_error"),
        ("groq", "server_error")]


def test_no_enabled_provider_is_an_error_not_a_hang():
    router, _, _ = make_router({}, env={})
    with pytest.raises(AllProvidersFailed, match="no provider is enabled"):
        run(router)


def test_error_messages_never_carry_key_values():
    router, _, _ = make_router({"gemini": [HttpError(429, "quota for key gem-secret-key exceeded")], "mistral": ["ok"]})
    r = run(router)
    assert "gem-secret-key" not in r.attempts[0].error and "***" in r.attempts[0].error


def test_unusable_answer_falls_to_the_next_provider():
    router, chats, sleeps = make_router({"gemini": ["not json at all"], "mistral": ['{"picks": []}']})

    def check(text):
        parse_json(text, {"required": ["picks"]})

    r = run(router, validate=check)
    assert r.provider == "mistral" and r.fallback_reason == "gemini bad output" and sleeps == []


def test_streaming_calls_on_token_per_chunk():
    router, _, _ = make_router({"gemini": ["one two three"]})
    got = []
    r = run(router, stream=True, on_token=got.append)
    assert "".join(got) == "one two three " and r.text == "one two three " and None not in got


def test_mid_stream_failure_resets_the_ui_then_continues_with_the_next_provider():
    router, _, _ = make_router({"gemini": [("stream", ["par", "tial"], HttpError(429))], "mistral": ["clean answer"]})
    got = []
    r = run(router, stream=True, on_token=got.append)
    assert got[:3] == ["par", "tial", None]  # partial text shown, then cleared
    assert "".join(c for c in got[3:]) == "clean answer " and r.text == "clean answer " and r.provider == "mistral"


# ---------- modes ----------


def test_mock_mode_returns_fixtures_and_streams_in_small_chunks_without_network():
    cfg = make_config(mode="mock")
    router, chats, _ = make_router({}, config=cfg)
    router.config = LLMConfig.model_validate({**cfg.model_dump(), "mock_fixtures_dir": "engine/tests/fixtures/llm"})
    chunks = []
    r = run(router, "n3_writeup", stream=True, on_token=chunks.append)
    assert r.provider == "mock" and len(chunks) > 3 and "".join(chunks) == r.text
    assert run(router, "n4_judge").text.strip().startswith("{")


def test_offline_mode_only_uses_ollama():
    cfg = make_config(mode="offline")
    router, chats, _ = make_router({"ollama": ["local answer"], "gemini": ["no"]}, config=cfg)
    router.registry.status["ollama"] = "enabled"
    r = run(router)
    assert (r.provider, r.model) == ("ollama", "llama3.1") and chats["gemini"].calls == 0


def test_parse_json_handles_fences_and_prose():
    assert parse_json('Sure!\n```json\n{"a": 1}\n```', {"required": ["a"]}) == {"a": 1}
    with pytest.raises(ValueError, match="missing"):
        parse_json('{"b": 1}', {"required": ["a"]})


def test_health_reports_mode_and_each_provider(monkeypatch):
    from fastapi.testclient import TestClient

    from engine import main
    from engine.llm import router as router_module

    router, _, _ = make_router({}, env={"GEMINI_API_KEY": "k"})
    router.registry.disable_auth_failed("gemini")
    monkeypatch.setattr(router_module, "_router", router)
    body = TestClient(main.app).get("/engine/health").json()
    assert body["status"] == "ok" and body["mode"] == "live"
    assert body["providers"] == {"deepseek": "disabled (no key)", "gemini": "disabled (auth failed)",
                                 "groq": "disabled (no key)", "mistral": "disabled (no key)",
                                 "ollama": "disabled (not running)"}


# ---- waiting out a rate limit ----

def test_retry_after_is_read_from_the_error_text_and_header():
    from engine.llm.router import retry_after

    assert retry_after(HttpError(429, "Rate limit reached. Please try again in 12.5s.")) == 12.5
    assert retry_after(HttpError(429, "Please retry in 1m30s")) == 90
    assert retry_after(HttpError(429, "'retryDelay': '34s'")) == 34
    assert retry_after(HttpError(429, "slow down")) is None
    e = HttpError(429)
    e.response = type("R", (), {"headers": {"retry-after": "7"}})()
    assert retry_after(e) == 7


def test_when_every_provider_is_rate_limited_it_waits_once_then_succeeds():
    router, chats, sleeps = make_router({
        "gemini": [HttpError(429, "try again in 5s"), "ok"], "mistral": [HttpError(429, "try again in 9s")],
        "groq": [HttpError(429, "try again in 3s")]})
    r = run(router)
    assert r.provider == "gemini" and sleeps == [4]  # the shortest hint (3s) + 1s
    assert chats["gemini"].calls == 2 and chats["mistral"].calls == 1  # second pass starts again in chain order


def test_it_only_waits_once():
    router, chats, sleeps = make_router({p: [HttpError(429, "try again in 2s")] for p in ("gemini", "mistral", "groq")})
    with pytest.raises(AllProvidersFailed):
        run(router)
    assert sleeps == [3] and all(c.calls == 2 for c in chats.values())


def test_a_wait_longer_than_the_cap_is_not_taken():
    router, chats, sleeps = make_router({p: [HttpError(429, "try again in 600s")] for p in ("gemini", "mistral", "groq")})
    with pytest.raises(AllProvidersFailed):
        run(router)
    assert sleeps == [] and all(c.calls == 1 for c in chats.values())


def test_a_non_rate_limit_failure_is_not_retried_on_the_second_pass():
    router, chats, sleeps = make_router({
        "gemini": [HttpError(429, "try again in 1s"), "ok"], "mistral": [HttpError(401, "invalid api key")],
        "groq": [HttpError(429, "try again in 1s"), "ok"]})
    assert run(router).provider == "gemini"
    assert chats["mistral"].calls == 1


def test_a_daily_quota_is_skipped_for_the_next_calls():
    router, chats, _ = make_router({
        "gemini": [HttpError(429, "Quota exceeded for metric requests per day")], "mistral": ["ok"]})
    assert run(router).provider == "mistral"
    assert run(router).provider == "mistral"
    assert chats["gemini"].calls == 1  # not asked again


def test_an_empty_answer_gets_one_more_try_from_the_same_provider():
    router, chats, _ = make_router({"gemini": ["", "fine"]})
    r = run(router)
    assert r.provider == "gemini" and chats["gemini"].calls == 2

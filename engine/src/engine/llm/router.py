from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Callable

from .config import LLMConfig
from .providers import ProviderRegistry, build_chat_model

log = logging.getLogger("engine.llm")

OnToken = Callable[["str | None"], None]


@dataclass
class Attempt:
    provider: str
    model: str
    outcome: str  # ok | rate_limit | auth | timeout | server_error | connection | bad_output | error
    error: str = ""
    latency: float = 0.0
    wait: float | None = None  # a rate limit's retry-after hint, in seconds


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def fallback_reason(self) -> str | None:
        """Why the first-choice provider did not answer, e.g. 'gemini rate limit'."""
        failed = [a for a in self.attempts if a.outcome != "ok"]
        if not failed:
            return None
        seen, parts = set(), []
        for a in failed:
            label = f"{a.provider} {a.outcome.replace('_', ' ')}"
            if label not in seen:
                seen.add(label)
                parts.append(label)
        return ", ".join(parts)

    def used(self) -> dict:
        return {"provider": self.provider, "model": self.model, "fallback_reason": self.fallback_reason}


class AllProvidersFailed(Exception):
    def __init__(self, step: str, attempts: list[Attempt]):
        self.step, self.attempts = step, attempts
        tried = "; ".join(f"{a.provider}:{a.model} -> {a.outcome}" for a in attempts) or "no provider is enabled for this step"
        super().__init__(f"Every provider failed for {step}: {tried}")


def classify(exc: BaseException) -> str:
    """Maps a provider error to the router's rules without importing each
    SDK's exception types: rate_limit / auth (never retried), timeout /
    server_error / connection (retried), anything else is 'error'."""
    status = None
    for obj in (exc, getattr(exc, "response", None)):
        for attr in ("status_code", "code", "status"):
            value = getattr(obj, attr, None)
            if isinstance(value, int):
                status = value
                break
        if status:
            break
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    if status == 429 or "ratelimit" in name or "resourceexhausted" in name or "rate limit" in msg or "quota" in msg \
            or "resource_exhausted" in msg:
        return "rate_limit"
    # 402 is DeepSeek's "insufficient balance": like a rejected key it needs the
    # user, so the provider is switched off until the engine restarts.
    if status in (401, 402, 403) or "authentication" in name or "permissiondenied" in name \
            or "api key not valid" in msg or "invalid api key" in msg or "invalid_api_key" in msg \
            or "unauthorized" in msg or "insufficient balance" in msg:
        return "auth"
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)) or "timeout" in name or "timed out" in msg:
        return "timeout"
    if status is not None and status >= 500:
        return "server_error"
    if "connect" in name or "connection" in msg or isinstance(exc, ConnectionError):
        return "connection"
    return "error"


RETRYABLE = {"timeout", "server_error", "connection"}

_HINTS = (
    re.compile(r"(?:retry|try again)[^0-9]{0,20}?((?:\d+(?:\.\d+)?\s*(?:ms|s|m|h)\s*)+)", re.I),
    re.compile(r"retry_?delay\W+(\d+(?:\.\d+)?)\s*s", re.I),
)
_PART = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h)", re.I)
_UNIT = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}
DAILY_MARKERS = ("per day", "perday", "daily", "tpd", "rpd")
EXHAUSTED_SECONDS = 3600  # a provider whose daily quota is gone is skipped for this long


def retry_after(exc: BaseException) -> float | None:
    """How long the provider asked us to wait, in seconds: the Retry-After
    header, or text such as 'try again in 12.5s' / 'retry in 1m30s'."""
    headers = getattr(getattr(exc, "response", None), "headers", None)
    try:
        value = headers.get("retry-after") if headers else None
        if value is not None:
            return float(value)
    except (TypeError, ValueError, AttributeError):
        pass
    msg = str(exc)
    for pattern in _HINTS:
        m = pattern.search(msg)
        if m:
            text = m.group(1)
            parts = _PART.findall(text)
            if parts:
                return sum(float(n) * _UNIT[u.lower()] for n, u in parts)
            return float(text)
    return None


def is_daily_limit(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return any(marker in msg for marker in DAILY_MARKERS)


def _text(content) -> str:
    """Chat chunks carry a string, or (Gemini) a list of parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p if isinstance(p, str) else p.get("text", "") for p in content if isinstance(p, (str, dict)))
    return ""


class Router:
    def __init__(self, config: LLMConfig, registry: ProviderRegistry, sleep=asyncio.sleep, build=build_chat_model):
        self.config, self.registry, self._sleep, self._build = config, registry, sleep, build
        self._exhausted: dict[str, float] = {}  # provider -> time its daily quota is tried again

    def _scrub(self, text: str) -> str:
        for secret in self.registry.secrets():
            text = text.replace(secret, "***")
        return text[:300]

    async def call_step(
        self,
        step: str,
        messages: list,
        stream: bool = False,
        on_token: OnToken | None = None,
        validate: Callable[[str], None] | None = None,
    ) -> LLMResult:
        """Runs one pipeline step. `validate` may raise ValueError for an
        answer that is unusable (e.g. bad JSON): that provider counts as
        failed and the next one is tried."""
        cfg = self.config
        if cfg.mode == "mock":
            return await self._mock(step, stream, on_token, validate)
        attempts: list[Attempt] = []
        chain = cfg.chain_for(step)
        for sweep in range(2):
            for provider, model in chain:
                if not self.registry.is_enabled(provider) or self._is_exhausted(provider):
                    continue
                if sweep == 1 and not self._rate_limited_last(attempts, provider, model):
                    continue  # second sweep: only the providers that were merely rate limited
                result = await self._try(step, provider, model, messages, stream, on_token, validate, attempts)
                if result:
                    return result
            wait = self._wait_before_second_sweep(attempts) if sweep == 0 else None
            if wait is None:
                break
            log.warning("step=%s every provider is rate limited; waiting %.0fs then trying again", step, wait)
            await self._sleep(wait)
        raise AllProvidersFailed(step, attempts)

    async def _try(self, step, provider, model, messages, stream, on_token, validate, attempts) -> LLMResult | None:
        """Calls one provider (with the same-provider retries for timeouts and
        5xx). Returns the result, or None after recording why it failed."""
        cfg = self.config
        for n in range(cfg.retries_per_provider + 1):
            started = time.monotonic()
            streamed = False
            meta: dict = {}
            try:
                chat = self._build(provider, model, cfg.timeout_seconds, cfg.steps[step].temperature, self.registry.env,
                                   cfg.steps[step].max_tokens, cfg.steps[step].thinking)
                async with asyncio.timeout(cfg.timeout_seconds * 2):
                    if stream:
                        text, agg = "", None
                        async for chunk in chat.astream(messages):
                            piece = _text(chunk.content)
                            agg = chunk if agg is None else agg + chunk
                            if piece:
                                text += piece
                                streamed = True
                                if on_token:
                                    on_token(piece)
                        usage = getattr(agg, "usage_metadata", None)
                    else:
                        reply = await chat.ainvoke(messages)
                        text, usage = _text(reply.content), getattr(reply, "usage_metadata", None)
                        meta = getattr(reply, "response_metadata", None) or {}
                if not text.strip():
                    why = meta.get("finish_reason") or meta.get("done_reason") or "unknown"
                    raise ValueError(f"empty answer (finish_reason={why}, output_tokens={(usage or {}).get('output_tokens')})")
                if validate:
                    validate(text)
            except Exception as e:  # noqa: BLE001 - classified below
                if streamed and on_token:
                    on_token(None)  # drop the partial text the UI already shows
                outcome = "bad_output" if isinstance(e, ValueError) else classify(e)
                attempt = Attempt(provider, model, outcome, self._scrub(f"{type(e).__name__}: {e}"), time.monotonic() - started)
                if outcome == "rate_limit":
                    attempt.wait = retry_after(e)
                    if is_daily_limit(e):
                        self._exhausted[provider] = time.monotonic() + EXHAUSTED_SECONDS
                        log.warning("%s daily quota used up: skipping it for %d minutes", provider, EXHAUSTED_SECONDS // 60)
                attempts.append(attempt)
                self._log(step, attempt)
            else:
                attempts.append(Attempt(provider, model, "ok", "", time.monotonic() - started))
                self._log(step, attempts[-1])
                usage = usage or {}
                return LLMResult(text, provider, model, usage.get("input_tokens"), usage.get("output_tokens"), attempts)
            if outcome == "auth":
                self.registry.disable_auth_failed(provider)
                return None
            if outcome == "bad_output" and n < 1:
                continue  # one more go at an empty or unusable answer from the same provider
            if outcome not in RETRYABLE:
                return None  # rate limit / unknown: next provider straight away
            if n < cfg.retries_per_provider:
                await self._sleep(cfg.backoff_base_seconds * 2 ** n)
        return None

    def _is_exhausted(self, provider: str) -> bool:
        until = self._exhausted.get(provider)
        if until is None:
            return False
        if time.monotonic() >= until:
            del self._exhausted[provider]
            return False
        return True

    @staticmethod
    def _rate_limited_last(attempts: list[Attempt], provider: str, model: str) -> bool:
        last = [a for a in attempts if a.provider == provider and a.model == model]
        return bool(last) and last[-1].outcome == "rate_limit"

    def _wait_before_second_sweep(self, attempts: list[Attempt]) -> float | None:
        """How long to wait before one more pass over the providers that were
        rate limited, or None if waiting is not worth it (a daily quota, or a
        wait longer than the configured cap)."""
        limited = [a for a in attempts if a.outcome == "rate_limit" and not self._is_exhausted(a.provider)
                   and self._rate_limited_last(attempts, a.provider, a.model)]
        if not limited:
            return None
        hints = [a.wait for a in limited if a.wait is not None]
        wait = min(hints) + 1 if hints else self.config.rate_limit_default_wait_seconds
        return wait if wait <= self.config.rate_limit_max_wait_seconds else None

    def _log(self, step: str, a: Attempt) -> None:
        log.log(logging.INFO if a.outcome == "ok" else logging.WARNING,
                "step=%s provider=%s model=%s outcome=%s latency=%.2fs%s", step, a.provider, a.model, a.outcome, a.latency,
                f" error={a.error}" if a.error else "")

    async def _mock(self, step, stream, on_token, validate) -> LLMResult:
        folder = self.config.fixtures_path()
        for ext in (".json", ".md"):
            path = folder / f"{step}{ext}"
            if path.exists():
                text = path.read_text(encoding="utf-8")
                break
        else:
            raise AllProvidersFailed(step, [Attempt("mock", "fixture", "error", f"no fixture {step}.json/.md in {folder}")])
        if validate:
            validate(text)
        if stream and on_token:
            for i in range(0, len(text), 24):  # small chunks so the UI path is exercised
                on_token(text[i:i + 24])
                await asyncio.sleep(0)
        return LLMResult(text, "mock", "fixture", attempts=[Attempt("mock", "fixture", "ok")])


# ---- process-wide router, built on first use ----

_router: Router | None = None


def get_router() -> Router:
    global _router
    if _router is None:
        from .config import load_config

        _router = Router(load_config(), ProviderRegistry())
    return _router


def reset_router() -> None:
    global _router
    _router = None


async def call_step(step: str, messages: list, stream: bool = False, on_token: OnToken | None = None, validate=None) -> LLMResult:
    return await get_router().call_step(step, messages, stream, on_token, validate)


def health() -> dict:
    r = get_router()
    return {"mode": r.config.mode, "providers": dict(r.registry.status)}

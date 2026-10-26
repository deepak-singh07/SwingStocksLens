from __future__ import annotations

import asyncio
import logging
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
    if status in (401, 403) or "authentication" in name or "permissiondenied" in name or "api key not valid" in msg \
            or "invalid api key" in msg or "invalid_api_key" in msg or "unauthorized" in msg:
        return "auth"
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)) or "timeout" in name or "timed out" in msg:
        return "timeout"
    if status is not None and status >= 500:
        return "server_error"
    if "connect" in name or "connection" in msg or isinstance(exc, ConnectionError):
        return "connection"
    return "error"


RETRYABLE = {"timeout", "server_error", "connection"}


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
        for provider, model in cfg.chain_for(step):
            if not self.registry.is_enabled(provider):
                continue
            for n in range(cfg.retries_per_provider + 1):
                started = time.monotonic()
                streamed = False
                meta: dict = {}
                try:
                    chat = self._build(provider, model, cfg.timeout_seconds, cfg.steps[step].temperature, self.registry.env,
                                       cfg.steps[step].max_tokens)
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
                    attempts.append(Attempt(provider, model, outcome, self._scrub(f"{type(e).__name__}: {e}"),
                                            time.monotonic() - started))
                    self._log(step, attempts[-1])
                else:
                    attempts.append(Attempt(provider, model, "ok", "", time.monotonic() - started))
                    self._log(step, attempts[-1])
                    usage = usage or {}
                    return LLMResult(text, provider, model, usage.get("input_tokens"), usage.get("output_tokens"), attempts)
                if outcome == "auth":
                    self.registry.disable_auth_failed(provider)
                    break
                if outcome not in RETRYABLE:
                    break  # rate limit / bad output / unknown: next provider straight away
                if n < cfg.retries_per_provider:
                    await self._sleep(cfg.backoff_base_seconds * 2 ** n)
        raise AllProvidersFailed(step, attempts)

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

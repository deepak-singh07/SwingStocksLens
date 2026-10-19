from __future__ import annotations

import asyncio
import json
import re
import threading
from typing import Callable, Protocol

from langchain_core.messages import HumanMessage, SystemMessage

from .router import LLMResult, Router


class LLMRefused(Exception):
    """A model declined to write the note; the pipeline keeps going without it."""


class LLM(Protocol):
    """What the pipeline needs from the model layer. Both calls name a pipeline
    *step*; which provider and model answer is decided by config/llm.yaml.
    Prompts, validation and quality retries live in pipeline.py, so tests
    swap in a fake without touching the network."""

    def complete_json(self, *, step: str, system: str, user: str, schema: dict) -> tuple[dict, LLMResult]: ...

    def stream_text(
        self, *, step: str, system: str, user: str, on_text: Callable[["str | None"], None]
    ) -> tuple[str, LLMResult]: ...


def parse_json(text: str, schema: dict) -> dict:
    """Pulls the JSON object out of a model answer (models wrap it in code
    fences or add a sentence) and checks the top-level keys the schema needs."""
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    body = fenced.group(1) if fenced else text
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in the answer")
    try:
        data = json.loads(body[start:end + 1])
    except json.JSONDecodeError as e:
        raise ValueError(f"answer is not valid JSON: {e.msg}") from None
    missing = [k for k in schema.get("required", []) if k not in data]
    if missing:
        raise ValueError(f"JSON is missing: {', '.join(missing)}")
    return data


def _with_schema(system: str, schema: dict) -> str:
    return (f"{system}\n\nReply with ONE JSON object and nothing else (no prose, no code fences). "
            f"It must match this JSON schema:\n{json.dumps(schema)}")


_loop: asyncio.AbstractEventLoop | None = None
_loop_lock = threading.Lock()


def _run(coro):
    """Runs a coroutine on one long-lived event loop (in a daemon thread).
    asyncio.run() per call closes its loop while the provider SDKs' HTTP
    clients are still cleaning up, which spams 'Event loop is closed'."""
    global _loop
    with _loop_lock:
        if _loop is None:
            _loop = asyncio.new_event_loop()
            threading.Thread(target=_loop.run_forever, daemon=True, name="llm-loop").start()
    return asyncio.run_coroutine_threadsafe(coro, _loop).result()


class RoutedLLM:
    """The sync face of the async router, for the pipeline's worker thread."""

    def __init__(self, router: Router):
        self.router = router

    def complete_json(self, *, step, system, user, schema):
        messages = [SystemMessage(_with_schema(system, schema)), HumanMessage(user)]
        parsed: dict = {}

        def check(text: str) -> None:
            parsed.clear()
            parsed.update(parse_json(text, schema))

        result = _run(self.router.call_step(step, messages, validate=check))
        return dict(parsed), result

    def stream_text(self, *, step, system, user, on_text):
        messages = [SystemMessage(system), HumanMessage(user)]
        result = _run(self.router.call_step(step, messages, stream=True, on_token=on_text))
        return result.text, result

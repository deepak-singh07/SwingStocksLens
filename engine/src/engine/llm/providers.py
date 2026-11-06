from __future__ import annotations

import logging
import os
import urllib.request

from langchain_core.language_models.chat_models import BaseChatModel

log = logging.getLogger("engine.llm")

KEY_VARS = {
    "deepseek": "DEEPSEEK_API_KEY", "gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY", "mistral": "MISTRAL_API_KEY",
}
LABELS = {"deepseek": "DeepSeek", "gemini": "Gemini", "groq": "Groq", "mistral": "Mistral", "ollama": "Ollama"}
DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEEPSEEK_URL = "https://api.deepseek.com"

ENABLED = "enabled"
NO_KEY = "disabled (no key)"
AUTH_FAILED = "disabled (auth failed)"
UNREACHABLE = "disabled (not running)"


def build_chat_model(
    provider: str, model: str, timeout: int, temperature: float = 0.0, env: dict | None = None, max_tokens: int = 8192,
    thinking: bool = False,
) -> BaseChatModel:
    """One LangChain chat model per provider. The SDKs' own retries are off
    (max_retries=0): the router does the retrying so it can tell a rate limit
    from a server error. `thinking` is honoured by DeepSeek, whose thinking
    mode is on by default and billed as output; the other providers ignore it."""
    env = os.environ if env is None else env
    if provider == "deepseek":
        from langchain_deepseek import ChatDeepSeek

        return ChatDeepSeek(
            model=model, api_key=env.get(KEY_VARS["deepseek"]), api_base=env.get("DEEPSEEK_BASE_URL") or DEEPSEEK_URL,
            temperature=temperature, timeout=timeout, max_retries=0, max_tokens=max_tokens,
            extra_body={"thinking": {"type": "enabled" if thinking else "disabled"}},
        )
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=model, google_api_key=env.get(KEY_VARS["gemini"]), temperature=temperature, timeout=timeout, max_retries=0,
            max_output_tokens=max_tokens,
        )
    if provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(
            model=model, api_key=env.get(KEY_VARS["groq"]), temperature=temperature, timeout=timeout, max_retries=0,
            max_tokens=max_tokens,
        )
    if provider == "mistral":
        from langchain_mistralai import ChatMistralAI

        return ChatMistralAI(
            model=model, api_key=env.get(KEY_VARS["mistral"]), temperature=temperature, timeout=timeout, max_retries=0,
            max_tokens=max_tokens,
        )
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=model, base_url=env.get("OLLAMA_BASE_URL") or DEFAULT_OLLAMA_URL, temperature=temperature,
            client_kwargs={"timeout": timeout}, num_predict=max_tokens,
        )
    raise ValueError(f"unknown provider '{provider}'")


def ollama_running(base_url: str) -> bool:
    try:
        with urllib.request.urlopen(base_url.rstrip("/") + "/api/tags", timeout=1.5):
            return True
    except Exception:
        return False


class ProviderRegistry:
    """Which providers can be used right now. A provider with no key is
    disabled at startup (one warning each); one whose key is rejected is
    disabled for the rest of the process. Key values are never logged."""

    def __init__(self, env: dict | None = None, ollama_probe=ollama_running):
        self.env = os.environ if env is None else env
        self.status: dict[str, str] = {}
        for provider, var in KEY_VARS.items():
            if (self.env.get(var) or "").strip():
                self.status[provider] = ENABLED
            else:
                self.status[provider] = NO_KEY
                log.warning("No %s: %s disabled", var, LABELS[provider])
        base = self.env.get("OLLAMA_BASE_URL") or DEFAULT_OLLAMA_URL
        if ollama_probe(base):
            self.status["ollama"] = ENABLED
        else:
            self.status["ollama"] = UNREACHABLE
            log.warning("Ollama is not running at %s: Ollama disabled", base)

    def is_enabled(self, provider: str) -> bool:
        return self.status.get(provider) == ENABLED

    def disable_auth_failed(self, provider: str) -> None:
        if self.status.get(provider) == ENABLED:
            self.status[provider] = AUTH_FAILED
            log.error("%s rejected its key: %s disabled until the engine restarts", LABELS[provider], LABELS[provider])

    def secrets(self) -> list[str]:
        return [v for var in KEY_VARS.values() if (v := (self.env.get(var) or "").strip())]

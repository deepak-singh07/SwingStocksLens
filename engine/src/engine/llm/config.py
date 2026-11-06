from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

PROVIDERS = ("deepseek", "gemini", "groq", "mistral", "ollama")
STEPS = ("n1_summary", "n2_rank", "n3_writeup", "n4_judge")

ENGINE_ROOT = Path(__file__).resolve().parents[3]  # .../engine
REPO_ROOT = ENGINE_ROOT.parent
DEFAULT_CONFIG_PATH = ENGINE_ROOT / "config" / "llm.yaml"


class ConfigError(ValueError):
    """The LLM config is unusable; the message says what to fix."""


def parse_entry(entry: str) -> tuple[str, str]:
    """'groq:openai/gpt-oss-20b' -> ('groq', 'openai/gpt-oss-20b'). Only the
    first colon splits, so Ollama tags like 'llama3.1:8b' stay whole."""
    provider, sep, model = entry.partition(":")
    if not sep or not model.strip():
        raise ValueError(f"'{entry}' must look like provider:model")
    if provider not in PROVIDERS:
        raise ValueError(f"unknown provider '{provider}' in '{entry}' (use one of {', '.join(PROVIDERS)})")
    return provider, model.strip()


class StepConfig(BaseModel):
    chain: list[str] = Field(min_length=1)
    temperature: float = Field(default=0.0, ge=0, le=2)
    # Reasoning models (gpt-oss, Gemini) spend part of this on thinking before they answer.
    max_tokens: int = Field(default=8192, ge=256)
    # DeepSeek's thinking mode is on by default and its reasoning is billed as
    # output, so it is off unless a step asks for it. Other providers ignore it.
    thinking: bool = False

    @field_validator("chain")
    @classmethod
    def _entries(cls, chain: list[str]) -> list[str]:
        for entry in chain:
            parse_entry(entry)
        return chain


class LLMConfig(BaseModel):
    mode: Literal["live", "offline", "mock"] = "live"
    steps: dict[str, StepConfig]
    retries_per_provider: int = Field(default=2, ge=0, le=10)
    backoff_base_seconds: float = Field(default=2.0, ge=0)
    timeout_seconds: int = Field(default=60, gt=0)
    # When every provider is rate limited, wait this long (the provider's own
    # hint if it gave one) and try once more, but never longer than the max.
    rate_limit_max_wait_seconds: float = Field(default=60, ge=0)
    rate_limit_default_wait_seconds: float = Field(default=20, ge=0)
    offline_model: str = "ollama:llama3.1"
    mock_fixtures_dir: str = "engine/tests/fixtures/llm"

    @field_validator("offline_model")
    @classmethod
    def _offline(cls, entry: str) -> str:
        parse_entry(entry)
        return entry

    @model_validator(mode="after")
    def _all_steps(self):
        missing = [s for s in STEPS if s not in self.steps]
        if missing:
            raise ValueError(f"steps is missing: {', '.join(missing)}")
        unknown = [s for s in self.steps if s not in STEPS]
        if unknown:
            raise ValueError(f"unknown step(s): {', '.join(unknown)} (known: {', '.join(STEPS)})")
        return self

    def chain_for(self, step: str) -> list[tuple[str, str]]:
        """The (provider, model) list the router walks for this step."""
        if self.mode == "offline":
            return [parse_entry(self.offline_model)]
        return [parse_entry(e) for e in self.steps[step].chain]

    def fixtures_path(self) -> Path:
        p = Path(self.mock_fixtures_dir)
        return p if p.is_absolute() else REPO_ROOT / p


def load_config(path: Path | str | None = None, env: dict | None = None) -> LLMConfig:
    """Reads and validates the YAML; LLM_MODE overrides `mode`. Raises
    ConfigError with a readable message so the engine fails at startup."""
    env = os.environ if env is None else env
    path = Path(path or env.get("LLM_CONFIG") or DEFAULT_CONFIG_PATH)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"LLM config not found: {path}") from None
    except yaml.YAMLError as e:
        raise ConfigError(f"LLM config {path} is not valid YAML: {e}") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"LLM config {path} must be a mapping")
    if env.get("LLM_MODE"):
        raw["mode"] = env["LLM_MODE"].strip().lower()
    try:
        return LLMConfig.model_validate(raw)
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(map(str, err['loc'])) or 'config'}: {err['msg']}" for err in e.errors())
        raise ConfigError(f"Bad LLM config ({path}): {problems}") from None

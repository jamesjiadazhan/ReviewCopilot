"""Provider-neutral LLM calls.

Anthropic models go through the official ``anthropic`` SDK. Every other
provider (OpenAI, Google Gemini, DeepSeek, Zhipu GLM, Moonshot Kimi, and any
custom OpenAI-compatible endpoint such as Ollama or OpenRouter) goes through
the ``openai`` SDK pointed at that provider's base URL.
"""

import json
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

CATALOG_PATH = Path(__file__).with_name("models.json")


def load_catalog():
    with open(CATALOG_PATH, encoding="utf-8") as f:
        return json.load(f)


@dataclass
class ModelConfig:
    provider: str
    model: str
    api_key: str = ""
    base_url: str = ""
    temperature: float | None = 0.0
    effort: str = "default"          # default | low | medium | high
    service_tier: str = "default"    # OpenAI only: "flex" = Batch-API prices, slower, may be busy
    max_output_tokens: int = 16000
    input_price: float = 0.0         # USD per 1M input tokens
    output_price: float = 0.0        # USD per 1M output tokens
    # capability hints from the catalog (all optional)
    kind: str = "openai"
    token_param: str = "max_tokens"
    supports_temperature: bool = True
    supports_effort: bool = False
    use_fallbacks: bool = False
    temperature_rejected: bool = False  # set when the provider refused our temperature at runtime
    _clients: dict = field(default_factory=dict, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def from_request(cls, data, require_key=True):
        """Build from the JSON the web UI sends, filling gaps from the catalog."""
        catalog = load_catalog()
        provider = data.get("provider", "openai")
        pinfo = catalog["providers"].get(provider)
        if pinfo is None:
            raise ValueError(f"Unknown provider: {provider}")
        model_id = (data.get("model") or "").strip()
        if not model_id:
            raise ValueError("Choose or type a model ID.")
        minfo = next((m for m in catalog["models"]
                      if m["provider"] == provider and m["id"] == model_id), {})

        api_key = (data.get("api_key") or "").strip() or os.environ.get(pinfo["env_key"], "")
        if not api_key:
            if provider == "custom" or not require_key:
                api_key = "not-needed"  # e.g. local Ollama ignores the key
            else:
                raise ValueError(
                    f"No API key for {pinfo['label']}. Enter it in the Model tab, pass --api-key, "
                    f"or set the {pinfo['env_key']} environment variable.")

        def num(name, default):
            v = data.get(name)
            if v in (None, ""):
                return default
            return float(v)

        temp = data.get("temperature")
        tier = (data.get("service_tier") or "default").strip().lower()
        if tier not in ("default", "flex"):
            raise ValueError("service_tier must be 'default' or 'flex'.")
        if tier == "flex" and provider != "openai":
            raise ValueError("Flex processing is an OpenAI option; choose Standard for this provider.")
        if tier == "flex" and minfo and "flex_input" not in minfo:
            raise ValueError(f"{model_id} does not offer Flex processing; choose Standard.")
        std_in, std_out = minfo.get("input", 0.0), minfo.get("output", 0.0)
        if tier == "flex" and minfo:
            std_in, std_out = minfo["flex_input"], minfo["flex_output"]
        return cls(
            provider=provider,
            model=model_id,
            api_key=api_key,
            base_url=(data.get("base_url") or "").strip() or pinfo["base_url"],
            temperature=None if temp in (None, "") else float(temp),
            effort=data.get("effort") or "default",
            max_output_tokens=int(data.get("max_output_tokens") or 16000),
            input_price=num("input_price", std_in),
            output_price=num("output_price", std_out),
            service_tier=tier,
            kind=pinfo["kind"],
            token_param=pinfo.get("token_param", "max_tokens"),
            supports_temperature=minfo.get("temperature", True),
            supports_effort=minfo.get("effort", pinfo["kind"] == "openai" and minfo.get("reasoning", False)),
            use_fallbacks=minfo.get("fallbacks", False),
        )

    def public(self):
        """Settings safe to write to disk (no API key)."""
        return {
            "provider": self.provider, "model": self.model, "base_url": self.base_url,
            "temperature_requested": self.temperature,
            # What was actually sent: None means the provider's default was used,
            # because the model rejects a custom temperature (e.g. GPT-6 family,
            # current Claude models) or none was requested.
            "temperature_sent": self.temperature if self._sends_temperature() else None,
            "service_tier": self.service_tier,
            "effort_requested": self.effort,
            "effort_sent": self._effort_value(),
            "max_output_tokens": self.max_output_tokens,
            "input_price_per_1M": self.input_price, "output_price_per_1M": self.output_price,
        }

    def _sends_temperature(self):
        """OpenAI-style APIs only. Reasoning models such as GPT-6 accept a custom
        temperature only when reasoning is switched off (effort 'none')."""
        if self.kind == "anthropic" or self.temperature is None or self.temperature_rejected:
            return False
        return self.supports_temperature or self.effort == "none"

    def _effort_value(self):
        if not self.supports_effort:
            return None
        if self.kind == "anthropic":
            # Current Claude models cannot switch thinking off; 'none' maps to the lowest level.
            return {"none": "low", "xhigh": "xhigh", "low": "low", "medium": "medium", "high": "high"}.get(self.effort)
        return self.effort if self.effort in EFFORT_LEVELS else None

    def cost(self, input_tokens, output_tokens):
        return (input_tokens * self.input_price + output_tokens * self.output_price) / 1_000_000


EFFORT_LEVELS = ("none", "low", "medium", "high", "xhigh")


@dataclass
class LLMResult:
    text: str
    input_tokens: int
    output_tokens: int


class LLMError(Exception):
    """Raised for errors that should not be retried (bad key, unknown model...)."""


def _client(cfg: ModelConfig):
    with cfg._lock:
        if "c" not in cfg._clients:
            if cfg.kind == "anthropic":
                import anthropic
                base = cfg.base_url.rstrip("/")
                kwargs = {"api_key": cfg.api_key, "max_retries": 3, "timeout": 600.0}
                if base and base != "https://api.anthropic.com":
                    kwargs["base_url"] = base
                cfg._clients["c"] = anthropic.Anthropic(**kwargs)
            else:
                import openai
                # Flex requests can queue for a while: allow 15 minutes (OpenAI's guidance).
                cfg._clients["c"] = openai.OpenAI(api_key=cfg.api_key, base_url=cfg.base_url, max_retries=3,
                                                  timeout=900.0 if cfg.service_tier == "flex" else 600.0)
        return cfg._clients["c"]


def complete(cfg: ModelConfig, system: str, prompt: str) -> LLMResult:
    if cfg.kind == "anthropic":
        return _complete_anthropic(cfg, system, prompt)
    return _complete_openai_compatible(cfg, system, prompt)


def _complete_anthropic(cfg, system, prompt):
    import anthropic
    client = _client(cfg)
    kwargs = dict(
        model=cfg.model,
        max_tokens=cfg.max_output_tokens,
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    # Sampling parameters (temperature) are not accepted by current Claude
    # models; depth/cost is controlled with effort instead.
    if cfg._effort_value():
        kwargs["output_config"] = {"effort": cfg._effort_value()}
    try:
        if cfg.use_fallbacks:
            resp = client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
        else:
            resp = client.messages.create(**kwargs)
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError,
            anthropic.NotFoundError) as e:
        raise LLMError(f"{type(e).__name__}: {getattr(e, 'message', e)}") from e
    except anthropic.BadRequestError as e:
        msg = getattr(e, "message", str(e))
        if "output_config" in msg or "effort" in msg:
            cfg.supports_effort = False
            return _complete_anthropic(cfg, system, prompt)
        if "fallback" in msg:
            cfg.use_fallbacks = False
            return _complete_anthropic(cfg, system, prompt)
        raise LLMError(f"Bad request: {msg}") from e

    u = resp.usage
    in_tok = (u.input_tokens or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0) \
        + (getattr(u, "cache_read_input_tokens", 0) or 0)
    out_tok = u.output_tokens or 0
    if resp.stop_reason == "refusal":
        raise RuntimeError("The model declined this request (stop_reason=refusal).")
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    if resp.stop_reason == "max_tokens" and not text.strip():
        raise RuntimeError("Hit max output tokens before producing an answer; raise "
                           "'Max output tokens' in Settings or lower the effort.")
    return LLMResult(text, in_tok, out_tok)


FLEX_MAX_WAITS = 8


def _retry_delay(err, attempt):
    """Seconds to wait after a 429: the server's retry-after(-ms) header, else exponential backoff with jitter."""
    import random
    h = getattr(getattr(err, "response", None), "headers", {}) or {}
    try:
        if h.get("retry-after-ms"):
            return min(float(h["retry-after-ms"]) / 1000, 120)
        if h.get("retry-after"):
            return min(float(h["retry-after"]), 120)
    except (TypeError, ValueError):
        pass
    return min(2 ** attempt, 60) * (0.5 + random.random())


def _complete_openai_compatible(cfg, system, prompt):
    import openai
    client = _client(cfg)
    kwargs = dict(
        model=cfg.model,
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": prompt}],
    )
    kwargs[cfg.token_param] = cfg.max_output_tokens
    if cfg._sends_temperature():
        kwargs["temperature"] = cfg.temperature
    if cfg._effort_value():
        kwargs["reasoning_effort"] = cfg._effort_value()
    if cfg.provider == "openai":
        kwargs["seed"] = 2023
        if cfg.service_tier == "flex":
            kwargs["service_tier"] = "flex"

    # Providers differ in which optional parameters they accept. On a 400 that
    # names a parameter, drop or rename it and try again (up to a few times).
    flex_waits = 0
    for _ in range(5 + FLEX_MAX_WAITS):
        try:
            resp = client.chat.completions.create(**kwargs)
            break
        except openai.RateLimitError as e:
            # Flex capacity busy: "429 flex_unavailable" is not billed. Wait as told, then retry.
            if kwargs.get("service_tier") == "flex" and "flex_unavailable" in str(e) and flex_waits < FLEX_MAX_WAITS:
                flex_waits += 1
                time.sleep(_retry_delay(e, flex_waits))
                continue
            raise
        except (openai.AuthenticationError, openai.PermissionDeniedError,
                openai.NotFoundError) as e:
            raise LLMError(f"{type(e).__name__}: {e}") from e
        except openai.BadRequestError as e:
            msg = str(e).lower()
            if "temperature" in msg and "temperature" in kwargs:
                kwargs.pop("temperature"); cfg.temperature_rejected = True; continue
            if "reasoning_effort" in msg and "reasoning_effort" in kwargs:
                kwargs.pop("reasoning_effort"); cfg.supports_effort = False; continue
            if "service_tier" in msg and "service_tier" in kwargs:
                raise LLMError(f"{cfg.model} does not accept Flex processing here; choose Standard. ({e})") from e
            if "seed" in msg and "seed" in kwargs:
                kwargs.pop("seed"); continue
            if "max_tokens" in msg and "max_tokens" in kwargs:
                kwargs["max_completion_tokens"] = kwargs.pop("max_tokens")
                cfg.token_param = "max_completion_tokens"; continue
            if "max_completion_tokens" in msg and "max_completion_tokens" in kwargs:
                kwargs["max_tokens"] = kwargs.pop("max_completion_tokens")
                cfg.token_param = "max_tokens"; continue
            raise LLMError(f"Bad request: {e}") from e
    else:
        raise LLMError("Provider rejected the request parameters.")

    u = resp.usage
    in_tok = getattr(u, "prompt_tokens", 0) or 0 if u else 0
    out_tok = getattr(u, "completion_tokens", 0) or 0 if u else 0
    total = getattr(u, "total_tokens", 0) or 0 if u else 0
    # Some compatible endpoints report reasoning tokens only in total_tokens.
    out_tok = max(out_tok, total - in_tok)
    text = (resp.choices[0].message.content or "") if resp.choices else ""
    return LLMResult(text, in_tok, out_tok)

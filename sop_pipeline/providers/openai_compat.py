"""One OpenAI-compatible Chat Completions client covering OpenAI, Groq, Gemini (OpenAI endpoint) and Ollama.

Gemini is the provider used for the live demo: base URL and model per https://ai.google.dev/gemini-api/docs/openai
(checked 2026-12-10).

Model defaults are presets only; always override with --model / SOP_MODEL for the model you actually use.
"""
from __future__ import annotations

import os
import re

import httpx

from .base import LLMRequest, LLMResponse, Provider, ProviderError, ProviderTimeout

PRESETS = {
    "openai": {"base_url": "https://api.openai.com/v1", "key_env": "OPENAI_API_KEY", "model": "gpt-4o-mini"},
    "groq": {"base_url": "https://api.groq.com/openai/v1", "key_env": "GROQ_API_KEY", "model": "llama-3.3-70b-versatile"},
    "gemini": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "key_env": "GEMINI_API_KEY", "model": "gemini-3.5-flash",
               "fallbacks": ["gemini-3.6-flash", "gemini-3.7-flash", "gemini-3.8-flash"]},
    "ollama": {"base_url": "http://localhost:11434/v1", "key_env": None, "model": "llama3.1"},
}


def retry_delay_seconds(r: httpx.Response) -> float:
    """Server-requested wait: Retry-After header, Google RetryInfo "retryDelay": "62s", or "retry in 17h16m11s"."""
    try:
        if r.headers.get("retry-after"):
            return float(r.headers["retry-after"])
    except ValueError:
        pass
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', r.text)
    if m:
        return float(m.group(1))
    m = re.search(r"retry in (?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", r.text)
    if m and any(m.groups()):
        h, mi, se = (float(x) if x else 0.0 for x in m.groups())
        return h * 3600 + mi * 60 + se
    return 0.0


class OpenAICompatProvider(Provider):
    def __init__(self, preset: str, model: str | None = None, base_url: str | None = None, timeout: float = 180.0,
                 fallbacks: list[str] | None = None):
        if preset not in PRESETS:
            raise ProviderError(f"unknown provider preset {preset!r}; choose from {sorted(PRESETS)}")
        p = PRESETS[preset]
        self.name = preset
        self.model = model or os.getenv("SOP_MODEL") or p["model"]
        self.base_url = (base_url or os.getenv("SOP_BASE_URL") or p["base_url"]).rstrip("/")
        self.api_key = os.getenv(p["key_env"]) if p["key_env"] else "ollama"
        if not self.api_key:
            raise ProviderError(f"{p['key_env']} is not set (copy .env.example to .env)")
        self.timeout = timeout
        env_fb = os.getenv("SOP_FALLBACK_MODELS")
        self.fallbacks = fallbacks if fallbacks is not None else (
            [m.strip() for m in env_fb.split(",") if m.strip()] if env_fb is not None else list(p.get("fallbacks", [])))

        self.exhausted: set[str] = set()  # models whose daily quota is used up: skipped for the rest of the run

    def _call(self, req: LLMRequest) -> LLMResponse:
        """Try the primary model, then each fallback, when a model is overloaded (503) or out of quota.

        A plain short rate limit (429 with a short retry delay) is NOT a reason to switch: it is retried on the
        same model by Provider.complete, honouring the server's delay.
        """
        last: ProviderTimeout | None = None
        chain = [m for m in [self.model, *self.fallbacks] if m not in self.exhausted]
        for model in dict.fromkeys(chain):
            try:
                return self._call_model(req, model)
            except ProviderTimeout as e:
                last = e
                if e.status == "quota":
                    self.exhausted.add(model)
                elif e.status != 503:
                    raise
        if last is None or last.status == "quota":
            raise ProviderTimeout(f"every model is out of quota: {sorted(self.exhausted)}", status="quota_all")
        raise last

    def _call_model(self, req: LLMRequest, model: str) -> LLMResponse:
        body = {
            "model": model,
            "messages": [{"role": "system", "content": req.system}, {"role": "user", "content": req.user}],
            "temperature": req.temperature,
            "max_tokens": req.max_output_tokens,
            "response_format": {"type": "json_object"},
        }
        try:
            r = httpx.post(f"{self.base_url}/chat/completions", json=body, timeout=self.timeout,
                           headers={"Authorization": f"Bearer {self.api_key}"})
        except (httpx.TimeoutException, httpx.TransportError) as e:
            raise ProviderTimeout(f"{type(e).__name__}") from e
        if r.status_code in (408, 409, 429) or r.status_code >= 500:
            delay = retry_delay_seconds(r)
            if r.status_code == 429 and (delay > 60 or "per day" in r.text.lower() or "perday" in r.text.lower()):
                raise ProviderTimeout(f"HTTP 429 quota exhausted ({model}, retry in {delay:.0f}s)", retry_after=delay, status="quota")
            raise ProviderTimeout(f"HTTP {r.status_code} ({model})", retry_after=delay, status=r.status_code)
        if r.status_code != 200:
            raise ProviderError(f"HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        choice = data["choices"][0]
        usage = data.get("usage") or {}
        return LLMResponse(
            text=choice["message"].get("content") or "",
            finish_reason=choice.get("finish_reason") or "stop",
            model=model,
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
        )

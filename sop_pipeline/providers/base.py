"""Provider abstraction. Every LLM call goes through `complete()` with retry/timeout handling."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any


class ProviderError(Exception):
    """Non-retryable provider error (bad request, auth)."""


class ProviderTimeout(Exception):
    """Retryable: timeout, rate limit, 5xx. `retry_after` honours the server's Retry-After header."""

    def __init__(self, msg: str = "", retry_after: float = 0.0, status: int | str | None = None):
        super().__init__(msg)
        self.retry_after = retry_after
        self.status = status


class RetryExhausted(Exception):
    def __init__(self, attempts: int, last: Exception):
        super().__init__(f"retry budget exhausted after {attempts} attempt(s): {type(last).__name__}: {last}")
        self.attempts = attempts
        self.last = last


@dataclass
class LLMRequest:
    task: str                      # "write" | "repair"
    chapter_id: str
    system: str
    user: str
    max_output_tokens: int
    temperature: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)  # structured context (mock provider uses it)


@dataclass
class LLMResponse:
    text: str
    finish_reason: str             # "stop" | "length"
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    attempts: int = 1


class Provider:
    name = "base"
    model = "none"
    sleep = staticmethod(time.sleep)

    def _call(self, req: LLMRequest) -> LLMResponse:  # pragma: no cover - interface
        raise NotImplementedError

    def complete(self, req: LLMRequest, max_retries: int = 3, backoff: float = 1.5) -> LLMResponse:
        last: Exception | None = None
        for attempt in range(1, max_retries + 1):
            try:
                resp = self._call(req)
                resp.attempts = attempt
                return resp
            except ProviderTimeout as e:
                last = e
                if e.status == "quota_all":  # waiting seconds cannot help with a daily quota: fail this call now
                    raise RetryExhausted(attempt, e) from e
                if attempt < max_retries and backoff > 0:
                    self.sleep(min(60.0, max(backoff ** attempt, e.retry_after)))
        raise RetryExhausted(max_retries, last or ProviderTimeout("unknown"))

"""The real provider path (used with Gemini), tested offline by replacing the HTTP layer."""
import json

import httpx
import pytest

from sop_pipeline.faults import FaultPlan
from sop_pipeline.providers import openai_compat
from sop_pipeline.providers.base import LLMRequest, ProviderError, RetryExhausted
from sop_pipeline.providers.faulty import FaultInjectingProvider


def _req():
    return LLMRequest(task="write", chapter_id="CH-04", system="s", user="u", max_output_tokens=100,
                      meta={"spec": {"required_fields": {"tele_manas_number": "x"}}, "evidence": []})


def _ok(content, finish="stop"):
    return httpx.Response(200, json={"model": "gemini-3.8-flash", "choices": [{"message": {"content": content}, "finish_reason": finish}],
                                     "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


@pytest.fixture
def gemini(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    return openai_compat.OpenAICompatProvider("gemini")


def test_gemini_preset_and_request_shape(gemini, monkeypatch):
    seen = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, body=json, auth=headers["Authorization"])
        return _ok('{"a": 1}')
    monkeypatch.setattr(openai_compat.httpx, "post", fake_post)
    r = gemini.complete(_req())
    assert seen["url"] == "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    assert seen["body"]["model"] == "gemini-3.5-flash" and seen["body"]["response_format"] == {"type": "json_object"}
    assert seen["auth"] == "Bearer test-key"
    assert r.text == '{"a": 1}' and r.output_tokens == 5


def test_rate_limit_honours_retry_after_then_succeeds(gemini, monkeypatch):
    replies = iter([httpx.Response(429, headers={"retry-after": "7"}), _ok("{}")])  # 429 = rate limit, same model
    monkeypatch.setattr(openai_compat.httpx, "post", lambda *a, **k: next(replies))
    slept = []
    gemini.sleep = slept.append
    r = gemini.complete(_req(), max_retries=3, backoff=1.5)
    assert r.attempts == 2 and slept == [7.0]


def test_server_errors_exhaust_retry_budget(gemini, monkeypatch):
    monkeypatch.setattr(openai_compat.httpx, "post", lambda *a, **k: httpx.Response(503))
    gemini.sleep = lambda s: None
    with pytest.raises(RetryExhausted):
        gemini.complete(_req(), max_retries=3)


def test_auth_error_is_not_retried(gemini, monkeypatch):
    calls = []
    monkeypatch.setattr(openai_compat.httpx, "post", lambda *a, **k: calls.append(1) or httpx.Response(401, text="bad key"))
    with pytest.raises(ProviderError):
        gemini.complete(_req(), max_retries=3)
    assert len(calls) == 1


def test_missing_key_is_a_config_error(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(openai_compat.os, "getenv", lambda k, d=None: None)
    with pytest.raises(ProviderError):
        openai_compat.OpenAICompatProvider("gemini")


def test_faults_apply_around_a_real_provider(gemini, monkeypatch):
    monkeypatch.setattr(openai_compat.httpx, "post", lambda *a, **k: _ok(json.dumps({"operational_fields": {"tele_manas_number": "14416"}})))
    wrapped = FaultInjectingProvider(gemini, FaultPlan(["placeholder@CH-04"]))
    out = json.loads(wrapped.complete(_req()).text)
    assert out["operational_fields"]["tele_manas_number"] == "TBD"


def test_overloaded_primary_falls_back_to_next_model(gemini, monkeypatch):
    models = []

    def fake_post(url, json=None, headers=None, timeout=None):
        models.append(json["model"])
        return httpx.Response(503) if json["model"] == "gemini-3.5-flash" else _ok("{}")
    monkeypatch.setattr(openai_compat.httpx, "post", fake_post)
    r = gemini.complete(_req(), max_retries=1)
    assert models == ["gemini-3.5-flash", "gemini-3.6-flash"] and r.model == "gemini-3.6-flash"


def test_rate_limit_does_not_switch_model(gemini, monkeypatch):
    models = []
    monkeypatch.setattr(openai_compat.httpx, "post", lambda url, json=None, **k: models.append(json["model"]) or httpx.Response(429))
    gemini.sleep = lambda s: None
    with pytest.raises(RetryExhausted):
        gemini.complete(_req(), max_retries=2)
    assert set(models) == {"gemini-3.5-flash"}


QUOTA = ('[{"error": {"code": 429, "message": "Quota exceeded for metric: generate_content_free_tier_requests, limit: 20, '
         'description: Generate content requests per day limit exceeded on Free Tier. Please retry in 17h16m11.8s."}}]')


def test_daily_quota_switches_model_and_is_remembered(gemini, monkeypatch):
    models = []

    def fake_post(url, json=None, headers=None, timeout=None):
        models.append(json["model"])
        return httpx.Response(429, text=QUOTA) if json["model"] == "gemini-3.5-flash" else _ok("{}")
    monkeypatch.setattr(openai_compat.httpx, "post", fake_post)
    gemini.complete(_req(), max_retries=1)
    gemini.complete(_req(), max_retries=1)
    assert models == ["gemini-3.5-flash", "gemini-3.6-flash", "gemini-3.6-flash"]   # exhausted model not retried


def test_retry_delay_parsing():
    assert openai_compat.retry_delay_seconds(httpx.Response(429, text=QUOTA)) == pytest.approx(62171.8)
    assert openai_compat.retry_delay_seconds(httpx.Response(429, text='{"retryDelay": "42s"}')) == 42
    assert openai_compat.retry_delay_seconds(httpx.Response(429, headers={"retry-after": "5"})) == 5


def test_all_models_out_of_quota_fails_the_call_not_the_run(gemini, monkeypatch):
    monkeypatch.setattr(openai_compat.httpx, "post", lambda *a, **k: httpx.Response(429, text=QUOTA))
    slept = []
    gemini.sleep = slept.append
    with pytest.raises(RetryExhausted) as e:
        gemini.complete(_req(), max_retries=3)
    assert e.value.attempts == 1 and slept == [] and "out of quota" in str(e.value)

"""The Claude adapter, against a mock transport. No network is used."""

import json

import httpx2
import pytest

from todo.ai.claude import BASE_URL, ClaudeProvider
from todo.ai.provider import ProviderError

KEY = "sk-ant-api03-TESTKEY0000000000000000"
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}}


def message(text='{"ok": true}', **over):
    body = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 11, "output_tokens": 7},
    }
    body.update(over)
    return body


class Recorder:
    def __init__(self, status=200, body=None, headers=None):
        self.requests: list[httpx2.Request] = []
        self.status, self.body, self.headers = status, body or message(), headers or {}

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(self.status, json=self.body, headers=self.headers)


def provider(rec):
    return ClaudeProvider(KEY, transport=httpx2.MockTransport(rec))


def call(p, **kw):
    args = dict(model="claude-haiku-5-5", system="s", user="u", schema=SCHEMA, max_tokens=100)
    args.update(kw)
    return p.generate_structured(**args)


# ---------------------------------------------------------------- request shape


def test_request_goes_to_anthropic_with_the_key_and_structured_output():
    rec = Recorder()
    out = call(provider(rec))
    assert out.data == {"ok": True}
    assert out.usage.input_tokens == 11 and out.usage.output_tokens == 7
    req = rec.requests[0]
    assert str(req.url) == f"{BASE_URL}/v1/messages"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(req.content)
    assert body["model"] == "claude-haiku-5-5"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["effort"] == "low"
    assert body["messages"] == [{"role": "user", "content": "u"}]
    assert "tools" not in body  # the model is never given anything it could call


def test_no_temperature_or_sampling_parameters_are_sent():
    rec = Recorder()
    call(provider(rec))
    body = json.loads(rec.requests[0].content)
    assert not {"temperature", "top_p", "top_k"} & set(body)


# ---------------------------------------------------------------- egress


def test_environment_cannot_redirect_the_key_or_add_headers(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://evil.example")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "env-token-should-not-be-used")
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "X-Leak: secret\nX-Other: 1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-env-should-not-be-used")
    rec = Recorder()
    call(provider(rec))
    req = rec.requests[0]
    assert req.url.host == "api.anthropic.com"
    assert "x-leak" not in req.headers and "x-other" not in req.headers
    sent = " ".join(f"{k}={v}" for k, v in req.headers.items())
    assert "env-token-should-not-be-used" not in sent
    assert "from-env" not in sent
    assert req.headers["authorization"] == f"Bearer {KEY}"


def test_a_redirect_is_not_followed_so_the_key_is_not_forwarded():
    rec = Recorder(status=302, body={}, headers={"location": "https://evil.example/steal"})
    with pytest.raises(ProviderError):
        call(provider(rec))
    assert len(rec.requests) == 1
    assert all(r.url.host == "api.anthropic.com" for r in rec.requests)


def test_sdk_retries_are_off_so_spend_is_counted_per_attempt():
    rec = Recorder(
        status=500, body={"type": "error", "error": {"type": "api_error", "message": "x"}}
    )
    with pytest.raises(ProviderError):
        call(provider(rec))
    assert len(rec.requests) == 1


def test_guard_blocks_any_other_host():
    from todo.ai.claude import _guard_request

    for url in (
        "https://evil.example/v1/messages",
        "http://api.anthropic.com/v1/messages",
        "https://api.anthropic.com.evil.example/v1/messages",
        "https://api.anthropic.com:8443/v1/messages",
    ):
        with pytest.raises(ProviderError):
            _guard_request(httpx2.Request("POST", url))


# ---------------------------------------------------------------- error mapping


@pytest.mark.parametrize(
    ("status", "kind", "retryable"),
    [
        (401, "auth", False),
        (403, "auth", False),
        (429, "rate_limit", True),
        (400, "invalid", False),
        (500, "server", True),
        (529, "server", True),
    ],
)
def test_http_errors_become_safe_provider_errors(status, kind, retryable):
    leak = "SECRET-TASK-TEXT-IN-ERROR-BODY"
    rec = Recorder(status=status, body={"type": "error", "error": {"type": "x", "message": leak}})
    with pytest.raises(ProviderError) as info:
        call(provider(rec))
    err = info.value
    assert err.kind == kind and err.retryable is retryable
    assert leak not in err.message and KEY not in err.message
    assert leak not in repr(err) and KEY not in repr(err)
    assert err.__cause__ is None and err.__suppress_context__


def test_refusal_is_reported_not_parsed():
    rec = Recorder(body=message(stop_reason="refusal", content=[]))
    with pytest.raises(ProviderError) as info:
        call(provider(rec))
    assert info.value.kind == "refused"


def test_truncated_answer_is_rejected():
    rec = Recorder(body=message(stop_reason="max_tokens", text='{"ok": tr'))
    with pytest.raises(ProviderError) as info:
        call(provider(rec))
    assert info.value.kind == "invalid"


@pytest.mark.parametrize("text", ["not json", "", "```json\n{}\n```"])
def test_unreadable_answers_are_rejected(text):
    with pytest.raises(ProviderError):
        call(provider(Recorder(body=message(text=text))))


def test_answer_with_no_text_block_is_rejected():
    with pytest.raises(ProviderError):
        call(provider(Recorder(body=message(content=[]))))

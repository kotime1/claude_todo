"""Claude adapter.

Egress controls (each has a test):
* The host is pinned to api.anthropic.com. Constructor arguments are explicit, so
  ANTHROPIC_BASE_URL, ANTHROPIC_AUTH_TOKEN, ANTHROPIC_PROFILE and the like cannot redirect
  or replace the credential.
* A request hook rejects any request not going to that exact host over HTTPS, and removes any
  header outside an allowlist. (The SDK also reads ANTHROPIC_CUSTOM_HEADERS from the
  environment; without this hook those headers would be sent with your key.)
* Redirects are not followed, so the key cannot be forwarded to another host.
* The SDK's own retries are off. The service decides whether to retry, so the spend cap and
  the audit log see every attempt.
"""

from __future__ import annotations

import json
from typing import Any

import anthropic
import httpx2

from .provider import Effort, ProviderError, StructuredResult, Usage

HOST = "api.anthropic.com"
BASE_URL = f"https://{HOST}"

_ALLOWED_HEADERS = frozenset(
    {
        "accept",
        "accept-encoding",
        "anthropic-version",
        "authorization",
        "x-api-key",
        "connection",
        "content-length",
        "content-type",
        "host",
        "user-agent",
    }
)

CONNECT_TIMEOUT = 10.0
READ_TIMEOUT = 90.0


def _guard_request(request: httpx2.Request) -> None:
    """Runs before every request leaves the process."""
    url = request.url
    if url.scheme != "https" or url.host != HOST or (url.port not in (None, 443)):
        # Raised before anything is sent. The URL is not echoed: it could carry a secret.
        raise ProviderError("Blocked a request to an unexpected address.", kind="blocked")
    for name in list(request.headers.keys()):
        lowered = name.lower()
        if lowered not in _ALLOWED_HEADERS and not lowered.startswith("x-stainless-"):
            del request.headers[name]


def build_client(
    api_key: str, *, transport: httpx2.BaseTransport | None = None
) -> anthropic.Anthropic:
    """A client that can only talk to Anthropic. ``transport`` is for tests."""
    kwargs: dict[str, Any] = {}
    if transport is not None:
        kwargs["transport"] = transport
    http = anthropic.DefaultHttpxClient(
        follow_redirects=False,
        timeout=httpx2.Timeout(READ_TIMEOUT, connect=CONNECT_TIMEOUT),
        event_hooks={"request": [_guard_request]},
        **kwargs,
    )
    return anthropic.Anthropic(
        api_key=api_key,
        auth_token=None,
        base_url=BASE_URL,
        max_retries=0,
        http_client=http,
        default_headers={},
    )


class ClaudeProvider:
    name = "anthropic"

    def __init__(self, api_key: str, *, transport: httpx2.BaseTransport | None = None):
        self._client = build_client(api_key, transport=transport)

    def generate_structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        max_tokens: int,
        effort: Effort = "low",
    ) -> StructuredResult:
        try:
            response = self._client.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": user}],
                output_config={
                    "effort": effort,
                    "format": {"type": "json_schema", "schema": schema},
                },
            )
        except ProviderError:
            raise
        except anthropic.AuthenticationError:
            raise ProviderError(
                "Claude rejected the API key. Check the key in Settings.", kind="auth"
            ) from None
        except anthropic.PermissionDeniedError:
            raise ProviderError(
                "This API key is not allowed to use that model.", kind="auth"
            ) from None
        except anthropic.RateLimitError:
            raise ProviderError(
                "Claude is rate limiting requests. Try again in a moment.",
                kind="rate_limit",
                retryable=True,
            ) from None
        except anthropic.BadRequestError:
            # Often a billing, model-access or schema problem. The body may echo input, so it is
            # not passed along.
            raise ProviderError(
                "Claude could not process that request. Check the model and your account.",
                kind="invalid",
            ) from None
        except anthropic.APITimeoutError:
            raise ProviderError(
                "Claude took too long to answer.", kind="network", retryable=True
            ) from None
        except anthropic.APIConnectionError:
            raise ProviderError(
                "Could not reach Claude. Check your connection.", kind="network", retryable=True
            ) from None
        except anthropic.APIStatusError as exc:
            retry = exc.status_code >= 500
            raise ProviderError(
                f"Claude had a problem (status {exc.status_code}).", kind="server", retryable=retry
            ) from None
        except anthropic.AnthropicError:
            raise ProviderError("The Claude request failed.", kind="error") from None

        if response.stop_reason == "refusal":
            raise ProviderError("Claude declined this request.", kind="refused")
        if response.stop_reason == "max_tokens":
            raise ProviderError("The answer was cut off. Try a shorter task.", kind="invalid")

        text = next((b.text for b in response.content if b.type == "text"), None)
        if text is None:
            raise ProviderError("Claude returned no answer.", kind="invalid")
        try:
            data = json.loads(text)
        except ValueError:
            raise ProviderError("Claude returned an unreadable answer.", kind="invalid") from None

        u = response.usage
        return StructuredResult(
            data=data,
            usage=Usage(
                input_tokens=u.input_tokens or 0,
                output_tokens=u.output_tokens or 0,
                cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
                cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
            ),
            model=response.model,
            request_id=getattr(response, "_request_id", None),
        )

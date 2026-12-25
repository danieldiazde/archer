"""Send one request to the Anthropic Messages API."""

import time
from collections.abc import Callable

import requests
from urllib3.exceptions import NewConnectionError

from .calls import ModelSpec, NotCharged, Reply

URL = "https://api.anthropic.com/v1/messages"
BUSY = (429, 500, 502, 503, 504, 529)
WAITS = (5, 20, 60)


def headers(spec: ModelSpec, key: str) -> dict[str, str]:
    key = key.strip()
    if not key:
        raise ValueError("Set ANTHROPIC_API_KEY.")
    # A line break inside would fail at every send, with the key in the error.
    if not (key.isascii() and key.isprintable()):
        raise ValueError("ANTHROPIC_API_KEY holds a character that cannot be sent.")
    return {
        "x-api-key": key,
        "anthropic-version": str(spec.settings["api_version"]),
    }


def nothing_sent(exc: requests.RequestException) -> bool:
    """True if the request surely never left this machine."""
    # A ValueError means that requests could not build the request at all.
    if isinstance(exc, requests.ConnectTimeout | ValueError):
        return True
    cause = getattr(exc.args[0] if exc.args else None, "reason", None)
    # Raised when the name is unknown or the connection is refused.
    return isinstance(cause, NewConnectionError)


def body(spec: ModelSpec, system: str, user: str) -> dict:
    """One message request. Batches send the same one, so both ask the same thing."""
    return {
        "model": spec.name,
        "max_tokens": spec.max_output,
        "system": system,
        "messages": [{"role": "user", "content": user}],
        "output_config": {"effort": spec.settings["effort"]},
    }


def _tokens_in(usage: dict) -> int:
    # Cached tokens are listed apart. Count them at full price, never as free.
    cached = ("cache_creation_input_tokens", "cache_read_input_tokens")
    return usage["input_tokens"] + sum(usage.get(name) or 0 for name in cached)


def reply(message: dict) -> Reply:
    parts = [b["text"] for b in message["content"] if b["type"] == "text"]
    return Reply(
        text="".join(parts),
        model=message["model"],
        finished=message["stop_reason"] == "end_turn",
        tokens_in=_tokens_in(message["usage"]),
        tokens_out=message["usage"]["output_tokens"],
    )


class Anthropic:
    def __init__(
        self,
        spec: ModelSpec,
        key: str,
        *,
        post: Callable[..., requests.Response] = requests.post,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.spec, self._post, self._sleep = spec, post, sleep
        self._headers = headers(spec, key)

    def __call__(self, system: str, user: str) -> Reply:
        request = body(self.spec, system, user)
        for wait in (*WAITS, None):
            try:
                response = self._post(
                    URL,
                    json=request,
                    headers=self._headers,
                    timeout=(10, 300),
                    allow_redirects=False,
                )
            except requests.RequestException as exc:
                if nothing_sent(exc):
                    # The original message can hold the key.
                    raise NotCharged("Could not connect.") from None
                raise
            if response.status_code == 200:
                return reply(response.json())
            if wait is None or response.status_code not in BUSY:
                break
            self._sleep(wait)
        # The body can repeat the request, so keep only the status.
        raise NotCharged(f"The provider answered {response.status_code}.")

"""Send one request to the Anthropic Messages API."""

import time
from collections.abc import Callable

import requests

from .calls import ModelSpec, NotCharged, Reply

URL = "https://api.anthropic.com/v1/messages"
BUSY = (429, 500, 502, 503, 504, 529)
WAITS = (5, 20, 60)


class Anthropic:
    def __init__(
        self,
        spec: ModelSpec,
        key: str,
        *,
        post: Callable[..., requests.Response] = requests.post,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not key.strip():
            raise ValueError("Set ANTHROPIC_API_KEY.")
        self.spec, self._post, self._sleep = spec, post, sleep
        self._headers = {
            "x-api-key": key.strip(),
            "anthropic-version": str(spec.settings["api_version"]),
        }

    def __call__(self, system: str, user: str) -> Reply:
        body = {
            "model": self.spec.name,
            "max_tokens": self.spec.max_output,
            "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"effort": self.spec.settings["effort"]},
        }
        for wait in (*WAITS, None):
            try:
                response = self._post(
                    URL, json=body, headers=self._headers, timeout=(10, 300)
                )
            except requests.ConnectTimeout as exc:
                raise NotCharged("Could not connect.") from exc
            if response.status_code == 200:
                return self._reply(response.json())
            if wait is None or response.status_code not in BUSY:
                break
            self._sleep(wait)
        # The body can repeat the request, so keep only the status.
        raise NotCharged(f"The provider answered {response.status_code}.")

    @staticmethod
    def _reply(data: dict) -> Reply:
        parts = [b["text"] for b in data["content"] if b["type"] == "text"]
        return Reply(
            text="".join(parts),
            model=data["model"],
            finished=data["stop_reason"] == "end_turn",
            tokens_in=data["usage"]["input_tokens"],
            tokens_out=data["usage"]["output_tokens"],
        )

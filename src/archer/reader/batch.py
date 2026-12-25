"""Send many requests to the Anthropic Message Batches API at half the price."""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import requests

from .calls import ModelSpec, NotCharged, Reply
from .client import BUSY, URL, WAITS, body, headers, nothing_sent, reply

BATCHES = f"{URL}/batches"
# The provider's limits for one batch.
MOST_REQUESTS = 100_000
MOST_BYTES = 256_000_000
# These statuses say that the provider turned the batch away. A 500, 502 or 504 can be a
# timeout: the batch may have been created behind it.
REFUSED = (*range(400, 500), 503, 529)
MOST_PAGES = 100


class Uncertain(Exception):
    """The batch may or may not exist. Sending it again could pay twice."""


class Unavailable(Exception):
    """The batch could not be read just now. Asking again is safe."""


@dataclass(frozen=True)
class Listed:
    """What the provider's list says about one batch."""

    id: str
    created: datetime
    requests: int


def item(spec: ModelSpec, custom_id: str, system: str, user: str) -> dict:
    return {"custom_id": custom_id, "params": body(spec, system, user)}


class AnthropicBatch:
    """Send many requests at once for half the price, and fetch the answers later."""

    def __init__(
        self,
        spec: ModelSpec,
        key: str,
        *,
        post: Callable[..., requests.Response] = requests.post,
        get: Callable[..., requests.Response] = requests.get,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.spec, self._post, self._get, self._sleep = spec, post, get, sleep
        self._headers = headers(spec, key)

    def submit(self, asked: list[tuple[str, str, str]]) -> str:
        """Send (custom id, system, user) requests once. Return the batch id."""
        sent = {"requests": [item(self.spec, *r) for r in asked]}
        try:
            # The first number also limits the upload, which can be 100 MB.
            response = self._post(
                BATCHES,
                json=sent,
                headers=self._headers,
                timeout=(300, 600),
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            # The original messages can hold the key.
            kind = type(exc).__name__
            if nothing_sent(exc):
                raise NotCharged(f"Nothing was sent: {kind}.") from None
            raise Uncertain(f"The send broke off: {kind}.") from None
        status = response.status_code
        if status in REFUSED:
            raise NotCharged(f"The provider answered {status}.")
        if status != 200:
            raise Uncertain(f"The provider answered {status}.")
        try:
            batch = response.json()["id"]
        except (ValueError, KeyError, TypeError) as exc:
            raise Uncertain("The provider accepted but gave no batch id.") from exc
        if not isinstance(batch, str) or not batch:
            raise Uncertain("The provider accepted but gave no batch id.")
        return batch

    def _fetch(self, url: str) -> requests.Response:
        for wait in (*WAITS, None):
            try:
                response = self._get(
                    url,
                    headers=self._headers,
                    timeout=(10, 300),
                    allow_redirects=False,
                )
            except requests.RequestException as exc:
                raise Unavailable(f"No connection: {type(exc).__name__}.") from None
            if response.status_code == 200:
                return response
            if wait is None or response.status_code not in BUSY:
                break
            self._sleep(wait)
        raise Unavailable(f"The provider answered {response.status_code}.")

    def recent(self) -> list[Listed]:
        """Every batch that the provider lists, newest first."""
        found: list[Listed] = []
        after = ""
        for _ in range(MOST_PAGES):
            try:
                page = self._fetch(f"{BATCHES}?limit=100{after}").json()
                for row in page["data"]:
                    created = datetime.fromisoformat(row["created_at"])
                    if created.tzinfo is None:
                        raise ValueError("A time without a zone.")
                    count = sum(row["request_counts"].values())
                    found.append(Listed(row["id"], created, count))
                if not page["has_more"]:
                    return found
                after = f"&after_id={page['last_id']}"
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise Unavailable("The list of batches could not be read.") from exc
        raise Unavailable("The list of batches is too long to read.")

    def collect(self, batch: str) -> dict[str, Reply | str | None] | None:
        """Return None while the batch runs. A string says why there is no answer.

        A None answer, or a request missing from the result, may have been charged.
        """
        try:
            found = self._fetch(f"{BATCHES}/{batch}").json()
            status = found["processing_status"]
            if status in ("in_progress", "canceling"):
                return None
            if status != "ended":
                raise Unavailable("The batch has an unknown status.")
            # After 29 days the provider deletes the answers. They are lost for good.
            if found.get("archived_at"):
                return {}
            url = found["results_url"]
            expected = sum(found["request_counts"].values())
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Unavailable("The batch status could not be understood.") from exc
        if not url:
            raise Unavailable("The batch ended without a place to fetch answers.")
        # The key goes with this request, so it may only go to the provider.
        if not url.startswith(f"{BATCHES}/"):
            raise Unavailable("The answers are at an unexpected address.")
        content = self._fetch(url).content
        results: dict[str, Reply | str | None] = {}
        try:
            # Only a newline ends a line. An answer may hold other line separators.
            for line in content.decode("utf8").split("\n"):
                if not line.strip():
                    continue
                row = json.loads(line)
                if row["custom_id"] in results:
                    raise Unavailable("The answers name one request twice.")
                results[row["custom_id"]] = _answer(row["result"])
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Unavailable("The answers could not be read.") from exc
        if len(results) < expected:
            raise Unavailable("Some answers are missing from the file.")
        return results


def _answer(result: dict) -> Reply | str | None:
    """None for a result that does not show whether it was charged."""
    kind = result["type"]
    if kind in ("canceled", "expired"):
        return kind
    if kind == "errored":
        # The error message can repeat the request, so keep only its type.
        error = result.get("error") or {}
        error = error.get("error") or error
        return f"errored: {str(error.get('type'))[:60]}"
    if kind == "succeeded":
        try:
            return reply(result["message"])
        except KeyError, TypeError, ValueError:
            return None
    return None

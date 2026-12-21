"""Collect raw OHLCV. No automatic source changes or implicit corporate actions."""

import os
from collections.abc import Callable, Iterator
from datetime import date, datetime, time
from http.client import HTTPException
from typing import Any, Literal, Self
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from ..journal import load_object
from ..strategy import _Contract

NY = ZoneInfo("America/New_York")
Provider = Literal["massive", "alpaca"]
Get = Callable[[Request], dict[str, Any]]


class FeedError(Exception):
    """Only fixed diagnostic codes are safe to publish."""


class Observation(_Contract):
    symbol: str
    session: date
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(gt=0)

    @model_validator(mode="after")
    def range_check(self) -> Self:
        if self.low > min(self.open, self.close) or self.high < max(
            self.open, self.close
        ):
            raise ValueError("Inconsistent OHLC")
        return self


class _NoRedirect(HTTPRedirectHandler):
    # Credentials must never follow an HTTP redirect.
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def get_json(request: Request) -> dict[str, Any]:
    try:
        with build_opener(_NoRedirect).open(request, timeout=20) as response:
            raw = response.read(16_000_001)
            if len(raw) > 16_000_000:
                raise FeedError("response_too_large")
            return load_object(raw)
    except HTTPError as exc:
        exc.close()
        raise FeedError(f"http_{exc.code}") from None
    except (OSError, HTTPException) as exc:
        raise FeedError("transport_error") from exc


def _key(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value or not value.isascii() or not value.isprintable():
        raise FeedError("missing_or_invalid_credentials")
    return value


def _massive(
    day: date, symbols: set[str], get: Get
) -> Iterator[tuple[str, date, dict[str, Any]]]:
    url = f"https://api.massive.com/v2/aggs/grouped/locale/us/market/stocks/{day}?adjusted=false&include_otc=false"
    result = get(
        Request(url, headers={"Authorization": "Bearer " + _key("MASSIVE_API_KEY")})
    )
    if result.get("status") != "OK" or result.get("adjusted") is not False:
        raise FeedError("unexpected_response")
    for bar in result["results"]:
        if bar["T"] in symbols:
            stamp = bar["t"]
            if type(stamp) is not int:
                raise FeedError("bad_timestamp")
            yield bar["T"], datetime.fromtimestamp(stamp / 1000, NY).date(), bar


def _alpaca(
    day: date, symbols: set[str], get: Get
) -> Iterator[tuple[str, date, dict[str, Any]]]:
    headers = {
        "APCA-API-KEY-ID": _key("APCA_API_KEY_ID"),
        "APCA-API-SECRET-KEY": _key("APCA_API_SECRET_KEY"),
    }
    names = sorted(symbols)
    for start in range(0, len(names), 100):
        group = names[start : start + 100]
        params = dict(
            symbols=",".join(group),
            timeframe="1Day",
            start=datetime.combine(day, time(0), NY).isoformat(),
            end=datetime.combine(day, time(16), NY).isoformat(),
            adjustment="raw",
            feed="sip",
            asof="-",
            limit="10000",
        )
        seen = set()
        for _ in range(10):
            url = "https://data.alpaca.markets/v2/stocks/bars?" + urlencode(params)
            page = get(Request(url, headers=headers))
            rows = page["bars"]
            if not isinstance(rows, dict) or not rows.keys() <= set(group):
                raise FeedError("unexpected_response")
            for name, bars in rows.items():
                for bar in bars:
                    ts = datetime.fromisoformat(bar["t"])
                    if ts.utcoffset() is None:
                        raise FeedError("bad_timestamp")
                    yield name, ts.astimezone(NY).date(), bar
            token = page.get("next_page_token")
            if token is None:
                break
            if not isinstance(token, str) or not token or token in seen:
                raise FeedError("bad_pagination")
            seen.add(token)
            params["page_token"] = token
        else:
            raise FeedError("bad_pagination")


def collect(
    source: Provider, day: date, names: tuple[str, ...], get: Get = get_json
) -> dict[str, Observation]:
    if (
        source not in ("massive", "alpaca")
        or not names
        or len(names) != len(set(names))
    ):
        raise ValueError("Invalid source or symbols")
    fetch = _massive if source == "massive" else _alpaca
    data = {}
    try:
        for name, session, b in fetch(day, set(names), get):
            if session != day:
                raise FeedError("wrong_session")
            if name in data:
                raise FeedError("duplicate_symbol")
            data[name] = Observation(
                symbol=name,
                session=day,
                open=b["o"],
                high=b["h"],
                low=b["l"],
                close=b["c"],
                volume=b["v"],
            )
    except (KeyError, TypeError, ValueError, OverflowError, OSError, RecursionError):
        raise FeedError("invalid_payload") from None
    return data

"""What every runner takes and returns.

A runner makes one forecast with one provider and returns a ``Reply`` built
from the provider's response alone: the model that answered, what it wrote,
what it searched for and read, and what it consumed. Nothing in a reply comes
from the forecaster's own account of itself.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from importlib import metadata
from typing import Any, TypeGuard

import httpx

from crosscast.models import Source

# A forecast with search can run for many minutes before its first byte.
CALL_TIMEOUT_SECONDS = 1800.0


class CallError(Exception):
    """A provider refused or failed a call made over plain HTTP."""

    def __init__(self, step: str, status_code: int | None, message: str) -> None:
        super().__init__(f"{step}: {message}" if message else step)
        self.status_code = status_code


class CapReached(Exception):
    """The call was not made, because it could have passed the spend cap."""


class SpendCap:
    """A ceiling on what one run may spend with a provider that bills per call.

    Each call reserves the most it is expected to cost before it is made and
    settles with what it did cost afterwards. A call whose cost never arrives
    settles at the amount it reserved. The ceiling is as good as that
    expectation: a call the provider bills above its reserve passes the cap by
    the difference, so the cap is set with room to spare below the balance.
    """

    def __init__(self, limit_usd: float) -> None:
        if not math.isfinite(limit_usd) or limit_usd < 0:
            raise ValueError("a spend cap is a finite amount of zero or more")
        self.limit_usd = limit_usd
        self.spent_usd = 0.0
        self._reserved_usd = 0.0
        self._lock = threading.Lock()

    def reserve(self, worst_case_usd: float) -> None:
        with self._lock:
            held = self.spent_usd + self._reserved_usd
            if not held + worst_case_usd <= self.limit_usd:
                raise CapReached(
                    f"not run: ${held:.2f} spent or held and up to ${worst_case_usd:.2f} more "
                    f"would pass the ${self.limit_usd:.2f} cap"
                )
            self._reserved_usd += worst_case_usd

    def release(self, worst_case_usd: float) -> None:
        """Give back a reserve whose call was never started."""
        with self._lock:
            self._reserved_usd -= worst_case_usd

    def settle(self, cost_usd: float | None, worst_case_usd: float) -> None:
        with self._lock:
            self._reserved_usd -= worst_case_usd
            self.spent_usd += worst_case_usd if cost_usd is None else cost_usd


@dataclass(frozen=True)
class Context:
    env: Mapping[str, str]
    http: httpx.Client
    today: date
    cap: SpendCap | None = None
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic


@dataclass
class Reply:
    model_version: str
    raw: Any
    final_message: str = ""
    # Set by forecasters that return a probability of their own: decision
    # models and services. A chat forecaster's is parsed from its message.
    probability: float | None = None
    refused: bool = False
    tokens: dict[str, int] = field(default_factory=dict)
    # Counts under the keys ``lineup.Price.cost`` charges for.
    billable: dict[str, int] = field(default_factory=dict)
    search_count: int = 0
    # The provider's own figure, where its response carries one.
    cost_usd: float | None = None
    queries: list[str] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)
    reasoning_summary: bool = False
    page_text: bool = False
    # False where the response marks no source as cited, so that an unmarked
    # source is not read as an unused one.
    marks_citations: bool = True
    # How many of each kind of part the response held, by the provider's own
    # names for them. Names and counts only, never what a part says.
    shape: dict[str, int] = field(default_factory=dict)
    # What was asked: the body of the request as it was sent, settings and
    # prompt included and credentials never. A response does not repeat it.
    request: dict[str, Any] = field(default_factory=dict)
    # What identifies the call to its provider and is in no response body: the
    # provider's ids for it and the client library that made it.
    call: dict[str, Any] = field(default_factory=dict)


def library(package: str) -> dict[str, str]:
    """The client library a call was made with, and its installed version."""
    try:
        return {"library": package, "version": metadata.version(package)}
    except metadata.PackageNotFoundError:
        return {"library": package}


def request_id(response: Any) -> str | None:
    """The provider's id for the request behind an SDK response object, where it has one."""
    value = getattr(response, "_request_id", None)
    return value if isinstance(value, str) else None


def merge_sources(listed: list[tuple[str, str | None]], cited: set[str]) -> list[Source]:
    """One entry per address, in first-seen order, marked when the answer cites it."""
    titles: dict[str, str | None] = {}
    for url, title in listed:
        if url and (url not in titles or titles[url] is None):
            titles[url] = title or titles.get(url)
    for url in sorted(cited):
        titles.setdefault(url, None)
    return [Source(url=url, title=title, cited=url in cited) for url, title in titles.items()]


def number(value: Any) -> TypeGuard[int | float]:
    """Whether a response field is a number; JSON's true and false are not."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def ints(value: Any) -> dict[str, int]:
    """The whole-number entries of a provider's usage object, by its own names."""
    if not isinstance(value, dict):
        return {}
    return {
        str(key): item
        for key, item in value.items()
        if isinstance(item, int) and not isinstance(item, bool)
    }

"""The forecasters a run calls, read from ``config/lineup.toml``.

A forecaster is a leaderboard row: a model family or a forecasting service.
Its entry names the provider that serves it, the exact model to call, the
setups it runs under and the list prices its cost is worked out from where the
provider's response carries token counts but no cost.
"""

from __future__ import annotations

import math
import tomllib
from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from crosscast.ids import ForecasterId
from crosscast.models import Setup


class Provider(StrEnum):
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    GOOGLE = "google"
    OPENROUTER = "openrouter"
    FUTURESEARCH = "futuresearch"


class Kind(StrEnum):
    """What a forecaster returns: prose to parse, or a probability of its own."""

    CHAT = "chat"
    DECISION = "decision"
    SERVICE = "service"


class Price(BaseModel):
    """List prices in US dollars: tokens per million, searches per thousand."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    input: float = Field(ge=0.0)
    output: float = Field(default=0.0, ge=0.0)
    cache_read: float | None = Field(default=None, ge=0.0)
    cache_write: float | None = Field(default=None, ge=0.0)
    search: float = Field(default=0.0, ge=0.0)

    def cost(self, billable: dict[str, int]) -> float:
        """The list-price cost of ``billable`` counts.

        The keys are ``input``, ``output``, ``cache_read``, ``cache_write`` and
        ``search``. Cached tokens are charged as plain input where the entry
        gives no cache price, so a missing price overstates and never hides
        spend. Prompt-length tiers and free allowances are not modelled: the
        figure is an estimate, and the provider's own bill is the amount.
        """
        rates = {
            "input": self.input,
            "output": self.output,
            "cache_read": self.input if self.cache_read is None else self.cache_read,
            "cache_write": self.input if self.cache_write is None else self.cache_write,
        }
        tokens = sum(billable.get(key, 0) * rate for key, rate in rates.items())
        return tokens / 1_000_000 + billable.get("search", 0) * self.search / 1_000


class Forecaster(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: ForecasterId
    provider: Provider
    kind: Kind
    model: str = Field(min_length=1)
    setups: tuple[Setup, ...] = Field(min_length=1)
    price: Price | None = None
    options: dict[str, str | float | bool] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _setups_fit_the_kind(self) -> Self:
        if len(set(self.setups)) != len(self.setups):
            raise ValueError("a setup is listed twice")
        allowed = {
            Kind.CHAT: {Setup.NATIVE, Setup.TOOLS_OFF, Setup.HOST_SEARCH},
            Kind.DECISION: {Setup.TOOLS_OFF},
            Kind.SERVICE: {Setup.SERVICE},
        }[self.kind]
        if not set(self.setups) <= allowed:
            raise ValueError(f"a {self.kind.value} forecaster cannot run under {self.setups}")
        if self.kind is Kind.SERVICE and self.provider is not Provider.FUTURESEARCH:
            raise ValueError("the only service is FutureSearch")
        if self.kind is Kind.SERVICE and not self.number("max_cost_usd", 0.0) > 0:
            # The spend cap reserves this amount, so a service without one is uncapped.
            raise ValueError(f"{self.id}: a service states a max_cost_usd above zero")
        return self

    def text(self, option: str, default: str) -> str:
        value = self.options.get(option, default)
        if not isinstance(value, str):
            raise ValueError(f"{self.id}: option {option} is not text")
        return value

    def number(self, option: str, default: float) -> float:
        value = self.options.get(option, default)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"{self.id}: option {option} is not a number")
        if not math.isfinite(value):
            raise ValueError(f"{self.id}: option {option} is not a finite number")
        return float(value)


class Lineup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    forecaster: tuple[Forecaster, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _ids_are_unique(self) -> Self:
        ids = [entry.id for entry in self.forecaster]
        if len(set(ids)) != len(ids):
            raise ValueError("a forecaster id is listed twice")
        return self

    def select(self, provider: Provider | None, only: frozenset[str]) -> list[Forecaster]:
        """The entries of one provider, narrowed to ``only`` when it names any."""
        unknown = only - {entry.id for entry in self.forecaster}
        if unknown:
            raise ValueError(f"not in the lineup: {', '.join(sorted(unknown))}")
        return [
            entry
            for entry in self.forecaster
            if (provider is None or entry.provider is provider) and (not only or entry.id in only)
        ]


def load(path: Path) -> Lineup:
    return Lineup.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))

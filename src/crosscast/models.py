"""The committed records: a question, its outcome, and one forecast of it.

Every model forbids unknown fields, so a record that validates carries exactly
what its schema names. ``SCHEMA_VERSION`` is 0 while the shapes are a draft: no
record of this shape is pre-registered until ``docs/freeze-record.md`` says so.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from crosscast.ids import ForecasterId, QuestionId, RoundId

SCHEMA_VERSION: Literal[0] = 0


class Domain(StrEnum):
    ECONOMY_MARKETS = "economy-markets"
    GEOPOLITICS_ELECTIONS = "geopolitics-elections"
    LAW_COURTS = "law-courts"
    SCIENCE_HEALTH_TECH = "science-health-tech"


class Sourcing(StrEnum):
    TEMPLATED = "templated"
    MARKET = "market"
    BESPOKE = "bespoke"


class Horizon(StrEnum):
    SHORT = "short"
    MEDIUM = "medium"
    LONG = "long"
    VERY_LONG = "very-long"


class Setup(StrEnum):
    NATIVE = "native"
    TOOLS_OFF = "tools-off"
    HOST_SEARCH = "host-search"
    REFERENCE_HARNESS = "reference-harness"
    SERVICE = "service"


class Status(StrEnum):
    OK = "ok"
    FAILED = "failed"
    REFUSED = "refused"


class Resolution(StrEnum):
    YES = "yes"
    NO = "no"
    ANNULLED = "annulled"


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[0] = Field(
        default=SCHEMA_VERSION, description="Version of this record's shape; 0 is the draft."
    )


class Question(Record):
    """One binary question, as it stood when its round opened."""

    question_id: QuestionId = Field(description="Stable id; also the question's directory name.")
    round_id: RoundId = Field(description="The round the question opened in.")
    domain: Domain = Field(description="The domain the question is scored under.")
    sourcing: Sourcing = Field(description="How the question was produced.")
    horizon: Horizon = Field(description="Time to resolution, which sets the re-forecast cadence.")
    text: str = Field(min_length=1, description="The question as every forecaster receives it.")
    resolution_criteria: str = Field(
        min_length=1, description="What makes the answer yes, written before the round opens."
    )
    resolution_source: str = Field(min_length=1, description="Where the outcome will be read from.")
    opens_at: AwareDatetime = Field(description="When forecasting on the question opened.")
    resolves_by: date = Field(description="The date by which the outcome is due.")
    event_group: str | None = Field(
        default=None,
        description="Shared by questions on one underlying event, to cap correlated questions.",
    )

    @model_validator(mode="after")
    def _resolves_after_opening(self) -> Self:
        if self.resolves_by < self.opens_at.date():
            raise ValueError("resolves_by is before opens_at")
        return self


class Outcome(Record):
    """How a question resolved."""

    question_id: QuestionId = Field(description="The question this outcome resolves.")
    resolution: Resolution = Field(description="The outcome; annulled questions are not scored.")
    resolved_at: AwareDatetime = Field(description="When the outcome was recorded.")
    source_url: str = Field(min_length=1, description="The page the outcome was read from.")
    reviewed: bool = Field(
        description="True when a person confirmed the outcome; false when it resolved from data."
    )


class Forecast(Record):
    """One forecaster's answer to one question in one round.

    The harness writes every field. ``probability``, ``summary`` and
    ``key_factors`` are parsed from the forecaster's final answer; the rest
    comes from the run itself, never from the forecaster's word.
    """

    question_id: QuestionId = Field(description="The question forecast.")
    round_id: RoundId = Field(
        description="The round the forecast was made in; a later round marks a re-forecast."
    )
    forecaster: ForecasterId = Field(description="The leaderboard row: a model line or service.")
    model_version: str = Field(min_length=1, description="The exact pinned version that answered.")
    setup: Setup = Field(description="The tools the forecaster ran with.")
    code_version: str = Field(
        pattern=r"^[0-9a-f]{40}$",
        description="The commit of this repository that produced the forecast.",
    )
    status: Status = Field(description="Whether a usable answer came back.")
    probability: float | None = Field(
        default=None, ge=0.0, le=1.0, description="Probability of yes; present only when ok."
    )
    summary: str | None = Field(default=None, description="The forecaster's own summary.")
    key_factors: list[str] = Field(
        default_factory=list, description="The factors the forecaster named as decisive."
    )
    created_at: AwareDatetime = Field(description="When the answer was received.")
    transcript_sha256: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
        description="Hash of the stored request and response the transcript is built from.",
    )

    @model_validator(mode="after")
    def _probability_matches_status(self) -> Self:
        if (self.status is Status.OK) != (self.probability is not None):
            raise ValueError("probability is present exactly when status is ok")
        return self


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    url: str = Field(
        min_length=1,
        description="The page's address, or the one a provider's forwarding link leads to.",
    )
    title: str | None = Field(default=None, description="The page's title, when reported.")
    cited: bool = Field(description="True when the final answer cites the page.")


class Sources(Record):
    """What the provider's response says the forecaster searched for and read."""

    queries: list[str] = Field(default_factory=list, description="Search queries, in order.")
    sources: list[Source] = Field(default_factory=list, description="Pages listed or cited.")


class Usage(Record):
    """What a forecast consumed, read from the provider's response."""

    tokens: dict[str, int] = Field(
        default_factory=dict, description="Token counts keyed by the provider's own type names."
    )
    search_count: int = Field(ge=0, description="Search calls the provider billed.")
    cost_usd: float = Field(ge=0.0, description="Cost of the forecast in US dollars.")
    latency_seconds: float = Field(ge=0.0, description="Wall-clock time of the call.")


RECORDS: dict[str, type[Record]] = {
    "question": Question,
    "outcome": Outcome,
    "forecast": Forecast,
    "sources": Sources,
    "usage": Usage,
}

"""Read the structured answer a chat forecaster ends its reply with.

The prompt asks for one JSON object carrying ``probability``, ``summary`` and
``key_factors``. Native search tools and schema-constrained output do not
always combine, so the object is parsed out of the final message instead of
being enforced by the provider. A reply without a usable object is a failed
forecast, and the caller records it as one.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


class AnswerError(Exception):
    """The final message carries no usable answer; the message says why."""


@dataclass(frozen=True)
class Answer:
    probability: float
    summary: str | None
    key_factors: list[str]


def _objects(text: str) -> list[dict[str, Any]]:
    """Every JSON object that starts at a brace in ``text``, in order."""
    decoder = json.JSONDecoder()
    found: list[dict[str, Any]] = []
    index = text.find("{")
    while index != -1:
        try:
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            end = index + 1
        else:
            if isinstance(value, dict):
                found.append(value)
        index = text.find("{", end)
    return found


def parse(final_message: str) -> Answer:
    """The last object in the message that names a probability."""
    candidates = [value for value in _objects(final_message) if "probability" in value]
    if not candidates:
        raise AnswerError("no JSON answer with a probability in the final message")
    answer = candidates[-1]
    probability = answer["probability"]
    if isinstance(probability, bool) or not isinstance(probability, int | float):
        raise AnswerError("probability is not a number")
    if not 0.0 <= probability <= 1.0:
        raise AnswerError("probability is outside 0 to 1")
    summary = answer.get("summary")
    factors = answer.get("key_factors")
    return Answer(
        probability=float(probability),
        summary=summary if isinstance(summary, str) and summary else None,
        key_factors=[item for item in factors if isinstance(item, str)]
        if isinstance(factors, list)
        else [],
    )

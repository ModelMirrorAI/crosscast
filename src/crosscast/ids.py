"""The identifiers every record and path is built from.

An identifier is a path component as well as a field, so each pattern admits
only lowercase letters, digits, dots and single hyphens: nothing that could
leave its directory or collide on a case-insensitive filesystem.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Annotated

from pydantic import StringConstraints

QUESTION_ID_PATTERN = r"^q-[a-z0-9]+(?:-[a-z0-9]+)*$"
ROUND_ID_PATTERN = r"^r-\d{4}-\d{2}-\d{2}$"
FORECASTER_ID_PATTERN = r"^[a-z0-9]+(?:[.-][a-z0-9]+)*$"

QuestionId = Annotated[str, StringConstraints(pattern=QUESTION_ID_PATTERN)]
RoundId = Annotated[str, StringConstraints(pattern=ROUND_ID_PATTERN)]
ForecasterId = Annotated[str, StringConstraints(pattern=FORECASTER_ID_PATTERN)]


def round_id(opened: date) -> str:
    """The id of the round that opens on ``opened``."""
    return f"r-{opened.isoformat()}"


def round_date(value: str) -> date:
    """The opening date a round id names; raises ``ValueError`` on a malformed id."""
    if not re.fullmatch(ROUND_ID_PATTERN, value):
        raise ValueError(f"not a round id: {value!r}")
    return date.fromisoformat(value.removeprefix("r-"))

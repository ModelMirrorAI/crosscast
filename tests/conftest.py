from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from crosscast import paths, serialize
from crosscast.models import (
    Domain,
    Forecast,
    Horizon,
    Question,
    Setup,
    Sourcing,
    Status,
    Usage,
)

REPO = Path(__file__).resolve().parents[1]
QUESTION_ID = "q-example-rate-cut"
ROUND_ID = "r-2027-01-04"
FORECASTER = "example-flagship"


def make_question() -> Question:
    return Question(
        question_id=QUESTION_ID,
        round_id=ROUND_ID,
        domain=Domain.ECONOMY_MARKETS,
        sourcing=Sourcing.BESPOKE,
        horizon=Horizon.SHORT,
        text="Will the example rate be cut by 2027-01-20?",
        resolution_criteria="Yes if the example bank announces a cut by the date.",
        resolution_source="The example bank's press releases.",
        opens_at=datetime(2027, 1, 4, 12, tzinfo=UTC),
        resolves_by=date(2027, 1, 20),
    )


def make_forecast(status: Status = Status.OK, probability: float | None = 0.4) -> Forecast:
    return Forecast(
        question_id=QUESTION_ID,
        round_id=ROUND_ID,
        forecaster=FORECASTER,
        model_version="example-model-1.0",
        setup=Setup.NATIVE,
        code_version="0" * 40,
        status=status,
        probability=probability,
        created_at=datetime(2027, 1, 4, 13, tzinfo=UTC),
    )


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """A data directory holding one question and one complete ok forecast of it."""
    root = tmp_path / "data"
    serialize.write(paths.question_dir(root, QUESTION_ID) / paths.QUESTION_FILE, make_question())
    cell = paths.live_forecast_dir(root, QUESTION_ID, FORECASTER, Setup.NATIVE, ROUND_ID)
    serialize.write(cell / paths.FORECAST_FILE, make_forecast())
    serialize.write(
        cell / paths.USAGE_FILE,
        Usage(tokens={"input": 10, "output": 5}, search_count=1, cost_usd=0.01, latency_seconds=2),
    )
    (cell / paths.FINAL_MESSAGE_FILE).write_text("Forty percent.\n", encoding="utf-8")
    return root

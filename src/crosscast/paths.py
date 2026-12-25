"""Where each committed record lives under the data directory.

Live forecasts sit under ``forecasts/live``. Backtest records get a sibling
folder of their own, so the two arms can never be scored together by accident.
"""

from __future__ import annotations

from pathlib import Path

from crosscast.models import Setup

QUESTION_FILE = "question.json"
OUTCOME_FILE = "outcome.json"
FORECAST_FILE = "forecast.json"
FINAL_MESSAGE_FILE = "final_message.md"
SOURCES_FILE = "sources.json"
USAGE_FILE = "usage.json"


def questions_root(data: Path) -> Path:
    return data / "questions"


def question_dir(data: Path, question_id: str) -> Path:
    return questions_root(data) / question_id


def live_root(data: Path) -> Path:
    return data / "forecasts" / "live"


def live_forecast_dir(
    data: Path, question_id: str, forecaster: str, setup: Setup, round_id: str
) -> Path:
    return live_root(data) / question_id / forecaster / setup.value / round_id

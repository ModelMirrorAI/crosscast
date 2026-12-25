"""Check that everything under the data directory is a record in its right place.

A file passes when it sits where ``crosscast.paths`` would put it, parses
against its model, and names the same ids as its path. Anything else under the
record folders is a problem: an unexpected file is reported, never skipped.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import ValidationError

from crosscast import paths
from crosscast.ids import FORECASTER_ID_PATTERN, QUESTION_ID_PATTERN, ROUND_ID_PATTERN
from crosscast.models import Forecast, Outcome, Question, Record, Setup, Sources, Status, Usage

_QUESTION_FILES: dict[str, type[Record]] = {
    paths.QUESTION_FILE: Question,
    paths.OUTCOME_FILE: Outcome,
}
_FORECAST_FILES: dict[str, type[Record]] = {
    paths.FORECAST_FILE: Forecast,
    paths.SOURCES_FILE: Sources,
    paths.USAGE_FILE: Usage,
}
_SETUPS = {setup.value for setup in Setup}


def _load[R: Record](path: Path, model: type[R], problems: list[str]) -> R | None:
    try:
        return model.model_validate(json.loads(path.read_text(encoding="utf-8")), strict=False)
    except (ValidationError, json.JSONDecodeError, UnicodeDecodeError) as error:
        problems.append(f"{path}: {error}")
        return None


def _files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file()) if root.is_dir() else []


def _check_questions(data: Path, problems: list[str]) -> set[str]:
    root = paths.questions_root(data)
    known: set[str] = set()
    for path in _files(root):
        parts = path.relative_to(root).parts
        if len(parts) != 2 or parts[1] not in _QUESTION_FILES:
            problems.append(f"{path}: not a question record")
            continue
        question_id, name = parts
        if not re.fullmatch(QUESTION_ID_PATTERN, question_id):
            problems.append(f"{path}: directory is not a question id")
            continue
        record = _load(path, _QUESTION_FILES[name], problems)
        if isinstance(record, Question | Outcome) and record.question_id != question_id:
            problems.append(f"{path}: question_id does not match its directory")
        if name == paths.QUESTION_FILE:
            known.add(question_id)
        elif not (path.parent / paths.QUESTION_FILE).is_file():
            problems.append(f"{path}: outcome without a question")
    return known


def _check_forecasts(data: Path, questions: set[str], problems: list[str]) -> None:
    root = paths.live_root(data)
    for path in _files(root):
        parts = path.relative_to(root).parts
        allowed = {*_FORECAST_FILES, paths.FINAL_MESSAGE_FILE}
        if len(parts) != 5 or parts[4] not in allowed:
            problems.append(f"{path}: not a forecast record")
            continue
        question_id, forecaster, setup, round_id, name = parts
        if not (
            re.fullmatch(QUESTION_ID_PATTERN, question_id)
            and re.fullmatch(FORECASTER_ID_PATTERN, forecaster)
            and setup in _SETUPS
            and re.fullmatch(ROUND_ID_PATTERN, round_id)
        ):
            problems.append(f"{path}: path is not question/forecaster/setup/round")
            continue
        if question_id not in questions:
            problems.append(f"{path}: forecast of an unknown question")
        if name == paths.FINAL_MESSAGE_FILE:
            if not (path.parent / paths.FORECAST_FILE).is_file():
                problems.append(f"{path}: final message without a forecast")
            continue
        record = _load(path, _FORECAST_FILES[name], problems)
        if not isinstance(record, Forecast):
            if not (path.parent / paths.FORECAST_FILE).is_file():
                problems.append(f"{path}: {name} without a forecast")
            continue
        named = (record.question_id, record.forecaster, record.setup.value, record.round_id)
        if named != (question_id, forecaster, setup, round_id):
            problems.append(f"{path}: ids do not match its path")
        if record.status is Status.OK:
            for required in (paths.FINAL_MESSAGE_FILE, paths.USAGE_FILE):
                if not (path.parent / required).is_file():
                    problems.append(f"{path}: an ok forecast needs {required} beside it")


def validate(data: Path) -> list[str]:
    """Every problem found under ``data``; an empty list means the tree is valid."""
    if not data.is_dir():
        return [f"{data}: not a directory"]
    problems: list[str] = []
    questions = _check_questions(data, problems)
    _check_forecasts(data, questions, problems)
    return problems

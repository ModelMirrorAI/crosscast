from __future__ import annotations

from pathlib import Path

import pytest

from crosscast import paths, serialize
from crosscast.cli import main
from crosscast.models import Setup, Status
from crosscast.validate import validate
from tests.conftest import FORECASTER, QUESTION_ID, REPO, ROUND_ID, make_forecast, make_question


def _cell(data: Path) -> Path:
    return paths.live_forecast_dir(data, QUESTION_ID, FORECASTER, Setup.NATIVE, ROUND_ID)


def test_complete_tree_is_valid(data: Path) -> None:
    assert validate(data) == []


def test_committed_data_is_valid() -> None:
    assert validate(REPO / "data") == []


def test_missing_directory_is_a_problem(tmp_path: Path) -> None:
    assert validate(tmp_path / "absent") != []


def test_unexpected_file_is_reported(data: Path) -> None:
    (paths.question_dir(data, QUESTION_ID) / "notes.txt").write_text("x", encoding="utf-8")
    (_cell(data) / "extra.json").write_text("{}", encoding="utf-8")
    assert len(validate(data)) == 2


def test_record_under_the_wrong_id_is_reported(data: Path) -> None:
    other = paths.question_dir(data, "q-other") / paths.QUESTION_FILE
    serialize.write(other, make_question())
    assert any("does not match its directory" in problem for problem in validate(data))


def test_forecast_under_the_wrong_path_is_reported(data: Path) -> None:
    wrong = paths.live_forecast_dir(data, QUESTION_ID, FORECASTER, Setup.TOOLS_OFF, ROUND_ID)
    serialize.write(wrong / paths.FORECAST_FILE, make_forecast(Status.FAILED, None))
    assert any("ids do not match its path" in problem for problem in validate(data))


def test_forecast_of_an_unknown_question_is_reported(data: Path) -> None:
    (paths.question_dir(data, QUESTION_ID) / paths.QUESTION_FILE).unlink()
    assert any("unknown question" in problem for problem in validate(data))


@pytest.mark.parametrize("name", [paths.FINAL_MESSAGE_FILE, paths.USAGE_FILE])
def test_ok_forecast_needs_its_companions(data: Path, name: str) -> None:
    (_cell(data) / name).unlink()
    assert any(f"needs {name}" in problem for problem in validate(data))


def test_failed_forecast_stands_alone(data: Path) -> None:
    cell = _cell(data)
    for name in (paths.FINAL_MESSAGE_FILE, paths.USAGE_FILE):
        (cell / name).unlink()
    serialize.write(cell / paths.FORECAST_FILE, make_forecast(Status.FAILED, None))
    assert validate(data) == []


def test_malformed_json_is_reported_not_raised(data: Path) -> None:
    (_cell(data) / paths.USAGE_FILE).write_text("{", encoding="utf-8")
    assert len(validate(data)) == 1


def test_outcome_needs_its_question(data: Path) -> None:
    orphan = paths.question_dir(data, "q-orphan") / paths.OUTCOME_FILE
    orphan.parent.mkdir(parents=True)
    orphan.write_text("{}", encoding="utf-8")
    assert any("outcome without a question" in problem for problem in validate(data))


def test_cli_exit_code_follows_the_result(data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validate", str(data)]) == 0
    (_cell(data) / paths.FORECAST_FILE).write_text("{}", encoding="utf-8")
    assert main(["validate", str(data)]) == 1
    assert "problem(s)" in capsys.readouterr().err

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from crosscast import ids
from crosscast.models import Forecast, Question, Status
from tests.conftest import make_forecast, make_question


def test_round_id_round_trips() -> None:
    assert ids.round_date(ids.round_id(date(2027, 1, 4))) == date(2027, 1, 4)


@pytest.mark.parametrize("value", ["2027-01-04", "r-2027-1-4", "r-2027-13-40", "../r-2027-01-04"])
def test_malformed_round_id_is_refused(value: str) -> None:
    with pytest.raises(ValueError):
        ids.round_date(value)


@pytest.mark.parametrize("value", ["Q-upper", "q-", "q-a--b", "q-a/b", "q-a b", "rate-cut"])
def test_malformed_question_id_is_refused(value: str) -> None:
    with pytest.raises(ValidationError):
        Question.model_validate(make_question().model_dump() | {"question_id": value})


def test_question_cannot_resolve_before_it_opens() -> None:
    with pytest.raises(ValidationError, match="before opens_at"):
        Question.model_validate(make_question().model_dump() | {"resolves_by": date(2027, 1, 3)})


def test_unknown_field_is_refused() -> None:
    with pytest.raises(ValidationError):
        Question.model_validate(make_question().model_dump() | {"market_price": 0.5})


def test_ok_forecast_needs_a_probability() -> None:
    with pytest.raises(ValidationError, match="exactly when status is ok"):
        make_forecast(Status.OK, None)


@pytest.mark.parametrize("status", [Status.FAILED, Status.REFUSED])
def test_failed_forecast_is_a_record_without_a_probability(status: Status) -> None:
    assert make_forecast(status, None).probability is None
    with pytest.raises(ValidationError, match="exactly when status is ok"):
        make_forecast(status, 0.5)


@pytest.mark.parametrize("probability", [-0.01, 1.01])
def test_probability_is_bounded(probability: float) -> None:
    with pytest.raises(ValidationError):
        make_forecast(Status.OK, probability)


@pytest.mark.parametrize("value", ["", "main", "abc123", "G" * 40])
def test_code_version_is_a_full_commit(value: str) -> None:
    with pytest.raises(ValidationError):
        Forecast.model_validate(make_forecast().model_dump() | {"code_version": value})


def test_naive_timestamp_is_refused() -> None:
    with pytest.raises(ValidationError):
        Forecast.model_validate(
            make_forecast().model_dump() | {"created_at": "2027-01-04T13:00:00"}
        )

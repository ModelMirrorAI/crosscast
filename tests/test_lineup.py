from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from crosscast import lineup
from crosscast.lineup import Forecaster, Kind, Price, Provider
from crosscast.models import Setup
from tests.conftest import REPO


def entry(**changes: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": "example-chat",
        "provider": "openai",
        "kind": "chat",
        "model": "example-1",
        "setups": ["native"],
    }
    return base | changes


def test_the_committed_lineup_loads_with_every_planned_forecaster() -> None:
    loaded = lineup.load(REPO / "config" / "lineup.toml")
    by_provider = {
        provider: [f for f in loaded.forecaster if f.provider is provider] for provider in Provider
    }
    chat = [f for f in loaded.forecaster if f.kind is Kind.CHAT]
    decision = [f for f in loaded.forecaster if f.kind is Kind.DECISION]
    # Sixteen chat models and Hydrogen standing by for Helium, five decision
    # models, and FutureSearch at both efforts.
    assert len(chat) == 17
    assert len(decision) == 5
    assert [f.id for f in by_provider[Provider.FUTURESEARCH]] == [
        "futuresearch",
        "futuresearch-low",
    ]
    # A lab's response carries no cost, so each of its entries needs prices.
    for provider in (Provider.ANTHROPIC, Provider.OPENAI, Provider.GOOGLE):
        assert all(f.price is not None for f in by_provider[provider])
    # Every Gemini model is called natively, through Vertex AI, never OpenRouter.
    assert not any("gemini" in f.model for f in by_provider[Provider.OPENROUTER])


def test_cost_charges_each_count_at_its_rate() -> None:
    price = Price(input=2.0, output=10.0, cache_read=0.1, cache_write=2.5, search=10.0)
    billable = {
        "input": 1_000_000,
        "output": 100_000,
        "cache_read": 1_000_000,
        "cache_write": 100_000,
        "search": 3,
    }
    assert price.cost(billable) == pytest.approx(2.0 + 1.0 + 0.1 + 0.25 + 0.03)


def test_cached_tokens_cost_as_input_when_no_cache_price_is_given() -> None:
    assert Price(input=4.0).cost({"cache_read": 500_000, "cache_write": 500_000}) == 4.0


@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "decision", "setups": ["native"]},
        {"kind": "service", "setups": ["service"]},
        {"setups": ["service"]},
        {"setups": ["native", "native"]},
        {"setups": []},
        {"id": "Not An Id"},
        {"surprise": 1},
    ],
)
def test_an_entry_that_does_not_fit_is_refused(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Forecaster.model_validate(entry(**changes))


def test_a_repeated_id_is_refused() -> None:
    with pytest.raises(ValidationError):
        lineup.Lineup.model_validate({"forecaster": [entry(), entry()]})


def test_select_narrows_by_provider_and_by_id(tmp_path: Path) -> None:
    loaded = lineup.Lineup.model_validate(
        {"forecaster": [entry(), entry(id="other", provider="google")]}
    )
    assert [f.id for f in loaded.select(Provider.GOOGLE, frozenset())] == ["other"]
    assert [f.id for f in loaded.select(None, frozenset({"example-chat"}))] == ["example-chat"]
    assert loaded.select(Provider.GOOGLE, frozenset({"example-chat"})) == []
    with pytest.raises(ValueError, match="not in the lineup: missing"):
        loaded.select(None, frozenset({"missing"}))


def test_options_are_read_by_type() -> None:
    forecaster = Forecaster.model_validate(entry(options={"effort": "low", "max_cost_usd": 3}))
    assert forecaster.text("effort", "high") == "low"
    assert forecaster.number("max_cost_usd", 5.0) == 3.0
    assert forecaster.setups == (Setup.NATIVE,)
    with pytest.raises(ValueError, match="not a number"):
        forecaster.number("effort", 1.0)
    with pytest.raises(ValueError, match="not text"):
        forecaster.text("max_cost_usd", "x")


def test_a_service_states_what_one_question_may_cost() -> None:
    entry = {"id": "fs", "provider": "futuresearch", "kind": "service", "model": "m"} | {
        "setups": ["service"]
    }
    for options in ({}, {"max_cost_usd": 0}, {"max_cost_usd": float("nan")}):
        with pytest.raises(ValueError, match=r"max_cost_usd|finite"):
            Forecaster.model_validate({**entry, "options": options})
    assert Forecaster.model_validate({**entry, "options": {"max_cost_usd": 3}}).kind.value == (
        "service"
    )

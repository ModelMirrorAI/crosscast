from __future__ import annotations

import pytest

from crosscast import answer

FULL = """Reasoning first. An aside in braces {not json} changes nothing.

```json
{
  "probability": 0.35,
  "summary": "Likely not.",
  "key_factors": ["base rate", 7, "recent data"],
  "base_rate_used": null,
  "what_would_change_my_mind": "a surprise"
}
```
"""


def test_the_closing_object_is_read() -> None:
    parsed = answer.parse(FULL)
    assert parsed.probability == 0.35
    assert parsed.summary == "Likely not."
    assert parsed.key_factors == ["base rate", "recent data"]


def test_the_last_object_with_a_probability_wins() -> None:
    text = '{"probability": 0.9} then, after more thought, {"probability": 0.2} and {"other": 1}'
    assert answer.parse(text).probability == 0.2


def test_whole_numbers_at_the_ends_are_probabilities() -> None:
    assert answer.parse('{"probability": 1}').probability == 1.0
    assert answer.parse('{"probability": 0}').probability == 0.0


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("I think about 40%.", "no JSON answer"),
        ('{"summary": "no number"}', "no JSON answer"),
        ('{"probability": "0.4"}', "not a number"),
        ('{"probability": true}', "not a number"),
        ('{"probability": 40}', "outside 0 to 1"),
        ('{"probability": -0.1}', "outside 0 to 1"),
        ('{"probability": 0.4', "no JSON answer"),
    ],
)
def test_an_unusable_answer_is_an_error(text: str, reason: str) -> None:
    with pytest.raises(answer.AnswerError, match=reason):
        answer.parse(text)

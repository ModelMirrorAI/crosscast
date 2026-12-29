from __future__ import annotations

from datetime import date

from crosscast import freeze_record
from tests.conftest import REPO

HEADER = "# Freeze record\n\nPreamble.\n\n"


def test_committed_record_is_well_formed() -> None:
    assert freeze_record.check(REPO / "docs" / "freeze-record.md") == []


def test_entries_are_parsed_in_order() -> None:
    text = HEADER + "## 2027-01-01 · First\n\nA.\n\n## 2027-01-01 · Second\n\nB.\n"
    entries, problems = freeze_record.parse(text)
    assert problems == []
    assert [(e.date, e.title, e.body) for e in entries] == [
        (date(2027, 1, 1), "First", "A."),
        (date(2027, 1, 1), "Second", "B."),
    ]


def test_out_of_order_entry_is_a_problem() -> None:
    text = HEADER + "## 2027-02-01 · Later\n\nA.\n\n## 2027-01-01 · Earlier\n\nB.\n"
    assert any("before the one above" in p for p in freeze_record.parse(text)[1])


def test_malformed_heading_is_a_problem() -> None:
    for heading in ("## Notes", "## 2027-01-01 - Hyphen", "## 2027-13-01 · Bad month"):
        assert freeze_record.parse(HEADER + heading + "\n\nBody.\n")[1] != []


def test_empty_entry_and_empty_record_are_problems() -> None:
    assert any("empty" in p for p in freeze_record.parse(HEADER + "## 2027-01-01 · X\n")[1])
    assert freeze_record.parse(HEADER)[1] == ["no entries"]


def test_missing_file_is_a_problem() -> None:
    assert freeze_record.check(REPO / "docs" / "absent.md") != []

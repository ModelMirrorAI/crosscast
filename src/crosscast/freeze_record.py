"""Read the freeze record and check its form.

The record is append-only: each entry is a level-two heading of the form
``## YYYY-MM-DD · title`` and entries run oldest first, so a new entry can only
go at the end. Whether a landed entry was edited is a question for git history;
this check holds the form that makes such an edit visible in a diff.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

_HEADING = re.compile(r"^## (?P<rest>.*)$")
_ENTRY = re.compile(r"^(?P<date>\d{4}-\d{2}-\d{2}) · (?P<title>\S.*)$")


@dataclass(frozen=True)
class Entry:
    date: date
    title: str
    body: str


def parse(text: str) -> tuple[list[Entry], list[str]]:
    """The record's entries, and every way its form is broken."""
    entries: list[Entry] = []
    problems: list[str] = []
    current: tuple[date, str] | None = None
    body: list[str] = []

    def close() -> None:
        if current is not None:
            text_body = "\n".join(body).strip()
            if not text_body:
                problems.append(f"entry {current[0]} · {current[1]}: empty")
            entries.append(Entry(current[0], current[1], text_body))

    for number, line in enumerate(text.splitlines(), start=1):
        heading = _HEADING.match(line)
        if heading is None:
            body.append(line)
            continue
        close()
        current, body = None, []
        entry = _ENTRY.match(heading["rest"])
        if entry is None:
            problems.append(f"line {number}: heading is not `## YYYY-MM-DD · title`")
            continue
        try:
            when = date.fromisoformat(entry["date"])
        except ValueError:
            problems.append(f"line {number}: {entry['date']} is not a date")
            continue
        if entries and when < entries[-1].date:
            problems.append(f"line {number}: entry is dated before the one above it")
        current = (when, entry["title"])
    close()
    if not entries:
        problems.append("no entries")
    return entries, problems


def check(path: Path) -> list[str]:
    if not path.is_file():
        return [f"{path}: missing"]
    return [f"{path}: {problem}" for problem in parse(path.read_text(encoding="utf-8"))[1]]

"""Export each record's JSON Schema, and detect a committed copy that has drifted."""

from __future__ import annotations

from pathlib import Path

from crosscast import serialize
from crosscast.models import RECORDS


def rendered() -> dict[str, str]:
    """File name to file content for every record schema."""
    return {
        f"{name}.schema.json": serialize.dumps(model.model_json_schema())
        for name, model in RECORDS.items()
    }


def export(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in rendered().items():
        (directory / name).write_text(content, encoding="utf-8")


def drift(directory: Path) -> list[str]:
    """Every way ``directory`` differs from what the models export."""
    expected = rendered()
    problems = [
        f"{directory / name}: out of date; run `crosscast export-schemas`"
        for name, content in expected.items()
        if not (directory / name).is_file()
        or (directory / name).read_text(encoding="utf-8") != content
    ]
    if directory.is_dir():
        problems += [
            f"{path}: no record has this schema"
            for path in sorted(directory.glob("*.schema.json"))
            if path.name not in expected
        ]
    return problems

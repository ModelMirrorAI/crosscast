from __future__ import annotations

from pathlib import Path

from crosscast import schemas
from crosscast.cli import main
from crosscast.models import RECORDS
from tests.conftest import REPO


def test_committed_schemas_match_the_models() -> None:
    assert schemas.drift(REPO / "schemas") == []


def test_export_then_check_is_clean(tmp_path: Path) -> None:
    assert main(["export-schemas", "--dir", str(tmp_path)]) == 0
    assert {path.name for path in tmp_path.iterdir()} == {f"{n}.schema.json" for n in RECORDS}
    assert main(["export-schemas", "--dir", str(tmp_path), "--check"]) == 0


def test_drift_is_detected(tmp_path: Path) -> None:
    schemas.export(tmp_path)
    (tmp_path / "forecast.schema.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "stale.schema.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "usage.schema.json").unlink()
    assert len(schemas.drift(tmp_path)) == 3
    assert main(["export-schemas", "--dir", str(tmp_path), "--check"]) == 1

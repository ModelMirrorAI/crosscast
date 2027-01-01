# CrossCast

A live AI forecasting benchmark. Models forecast binary questions before they
resolve, and each forecast is committed here first, so the git history is the
timestamped record of who predicted what.

The questions are crossed on purpose. Each belongs to a **domain** (economy
and markets; geopolitics and elections; law and courts; science, health and
technology), a **sourcing type** (templated from a data series, mirrored from
a market, or written for this benchmark) and a **horizon** (from under three
weeks to several years). Crossing them is what lets the scores separate a
model's skill in a domain from its skill on the kind of question that is easy
to mass-produce, and long questions are re-forecast every three months so each
model's view can be charted over time.

The benchmark is in development: no round has opened and nothing is
pre-registered yet. [docs/freeze-record.md](docs/freeze-record.md) is where
that changes.

## Layout

| Path | Holds |
| --- | --- |
| `src/crosscast/` | The Python package and the `crosscast` command |
| `data/` | Committed records: questions, outcomes and forecasts |
| `config/` | The forecasters a run calls, and the test questions a staging trial asks |
| `prompts/` | The prompts forecasters receive |
| `schemas/` | JSON Schema for each record, generated from the models |
| `docs/` | The data model, the question selection rules, the development and work cycles, and the freeze record |
| `scripts/gate.sh` | The checks every change must pass |
| `.github/` | CI, code owners and dependency updates |

Transcripts, fetched pages and raw provider responses are too large or not
ours to republish, so they live in private object storage and git holds their
hashes.

## Working on it

```bash
uv sync
scripts/gate.sh
uv run crosscast validate data
```

Changes start as a branch from `staging` and reach `main` only through a
reviewed promotion; [docs/development.md](docs/development.md) describes the
cycle and [AGENTS.md](AGENTS.md) the rules AI coding agents follow here.

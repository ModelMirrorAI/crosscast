# Development cycle

```
main     ──●─────────────────●────────  the record; what prod runs
           │                 ↑ promotion (maintainer approves)
           ↓ sync            │
staging  ──●──●────●────●────●────────  integration
              ↑    ↑    ↑
              feature branches, cut from staging
```

- **`main`** is the pre-registration record and the code the scheduled runs
  use. Code and configuration reach it only through a promotion PR from
  `staging`. Forecast and score records are committed to it directly by the
  pipeline.
- **`staging`** is where changes integrate. A feature branch is cut from it
  and merged back by PR. Every merge on either branch is a merge commit, so
  the two branches keep a shared history.
- **Environments.** GitHub environment `prod` admits `main` only and holds the
  production sign-ins and bucket. Environment `staging` has its own low-limit
  sign-ins and bucket and is used to rehearse a run before it is promoted.
- **Code owners.** [.github/CODEOWNERS](../.github/CODEOWNERS) lists the paths
  whose changes wait for the maintainer's review even into `staging`.
- **Freeze record.** A change to question selection, prompts, the model lineup
  or scoring lands as a dated entry in [freeze-record.md](freeze-record.md)
  before the round it affects.

## Changing things around a round

A round opens when its questions are fixed and closes when every forecast of
them is committed, normally the same day. A new round opens every two weeks.
Questions then wait to resolve for weeks or years, and that wait holds nothing
up: a change affects the rounds that open after it, and committed forecasts
stay as they are.

A fix can land at any time. What it touches decides what it owes:

| The change touches | What it owes | Takes effect |
| --- | --- | --- |
| Bugs, infrastructure, retries, docs: nothing a forecaster sees and nothing a score depends on | Nothing beyond the PR | When promoted |
| Prompts, question selection or the model lineup | A freeze-record entry in the same PR | From the next round to open |
| The same, where the round now open needs it | An entry that names the round and the fault; every affected forecast is collected again before any of its questions resolves; the originals are kept and marked as replaced | In the named round |
| Scoring | An entry; every past round is then scored again the same way | For all rounds at once |

A change reaches the round now open only to correct a fault: the wrong
question text was sent, a tool was switched off by mistake, a model was pinned
to the wrong version. A forecast nobody liked is not a fault.

Every forecast records `code_version`, the commit of this repository that
produced it. The prompts, lineup and settings are files in that commit, so two
forecasts made under different rules can always be told apart in the data.

## Checks

`scripts/gate.sh` is the single definition of the gate, and CI's `gate` job
runs it unchanged: the lockfile matches, lint and format, types, tests, every
record under `data/` validates, `schemas/` matches the models, and the freeze
record is well formed. CI's `lint-actions` job checks the workflows themselves.
The `codeql` workflow scans the Python package and the workflows on every pull
request and push to either branch, and once a week.

Dependencies are locked in `uv.lock` and CI installs with `uv sync --locked`,
so a check runs against the versions the lockfile names.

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

## Checks

`scripts/gate.sh` is the single definition of the gate, and CI's `gate` job
runs it unchanged: the lockfile matches, lint and format, types, tests, every
record under `data/` validates, `schemas/` matches the models, and the freeze
record is well formed. CI's `lint-actions` job checks the workflows themselves.
The `codeql` workflow scans the Python package and the workflows on every pull
request and push to either branch, and once a week.

Dependencies are locked in `uv.lock` and CI installs with `uv sync --locked`,
so a check runs against the versions the lockfile names.

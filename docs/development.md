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

## Checking the sign-ins

The `signin-check` workflow proves that a job bound to the `staging`
environment can reach every provider: it writes and reads one object in the
staging bucket, makes one short model call each to Anthropic, OpenAI and
Google, exchanges a token with OpenRouter and reads the key it acts as, and
reads the FutureSearch account's billing record. The last two cost nothing, so
they pass without credit on either account. It is started by hand:

```bash
gh workflow run signin-check.yml --ref staging
```

Each provider is a job of its own and prints one line: `ok`, or `FAILED` with
the step or kind of error and the HTTP status where there is one. The line
never carries a token, a key or a balance. The AWS role, region and bucket are
environment secrets and never print. The other providers' federation ids are
environment variables: they are not credentials, and GitHub prints them in the
log. `uv run crosscast signin-check <provider>` is the
same check for one provider. Run it again after any change to a provider's
federation settings or to an environment's variables.

## Checks

`scripts/gate.sh` is the single definition of the gate, and CI's `gate` job
runs it unchanged: the lockfile matches, lint and format, types, tests, every
record under `data/` validates, `schemas/` matches the models, and the freeze
record is well formed. CI's `lint-actions` job checks the workflows themselves:
zizmor for what they may do, actionlint for whether GitHub will start them.
The `codeql` workflow scans the Python package and the workflows on every pull
request and push to either branch, and once a week.

Dependencies are locked in `uv.lock` and CI installs with `uv sync --locked`,
so a check runs against the versions the lockfile names.

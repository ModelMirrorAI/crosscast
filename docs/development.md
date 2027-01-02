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
  before the round it affects. The selection rules are in
  [question-selection.md](question-selection.md).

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

## Rehearsing a round's forecasts

The `trial` workflow makes real forecasts with the staging sign-ins: every
forecaster in [config/lineup.toml](../config/lineup.toml) answers the test
questions in [config/trial-questions.json](../config/trial-questions.json),
under each setup its entry lists. It shows which models the staging accounts
can reach, what each provider's response carries, and what a forecast costs.
It spends money, so it is started by hand:

```bash
gh workflow run trial.yml --ref staging
gh workflow run trial.yml --ref staging -f forecasters=google-helium,google-decision -f questions=1
```

| Input | Default | Meaning |
| --- | --- | --- |
| `forecasters` | `all` | Forecaster ids from the lineup, comma-separated |
| `questions` | `0` | How many of the test questions to use; 0 uses all four |
| `futuresearch_cap` | `12` | The most the run may spend with FutureSearch, in US dollars |

Each forecaster and question yields a cell in the layout
[data-model.md](data-model.md) gives for a live forecast, plus a
`capture.json` that says why a forecast is not `ok` and which optional outputs
came back: search queries, listed and cited sources, page text and a reasoning
summary. Claude's search tool marks no source as cited, so its cited count is
empty and not zero. For Anthropic it also counts the kinds of part the response held, by
name only, which shows a kind of part the reader does not yet read. A model
the account may not use, an answer that cannot be parsed and a question
skipped for the spend cap are each a forecast with status `failed` or
`refused` and the reason, so they do not fail the run. A provider's job fails
only when no forecast in it is `ok`, which means the job is broken and not a
model, or that it was started with nothing it could do.

A trial's cells are rehearsals. They are written outside `data/`, uploaded as
run artifacts for 30 days, and summarized in the run's `report` job: one row
per forecaster and setup, then every forecast that is not `ok`, then the
parts each counted response held. The raw provider responses go to the
staging bucket under
`trial/<run id>/<attempt>/raw/` and into no artifact, and each `forecast.json`
carries the hash of its own. Each is stored with the request that was sent
for it, settings and prompt included, and with what names the call to its
provider: the provider's request ids and the client library's version. No
response repeats these, and a later question to a provider about one call
needs them.

Beside each stored response goes its transcript, `transcript.json`: the call
as one ordered list of steps in the same shape for every provider (what was
asked, then each thing the model thought, searched for, opened and wrote, then
its answer). It is built from the stored request and response alone, so it
adds nothing a provider did not report and can be built again at any time. A
step says where a provider withheld something, and a part of the model's turn
the builder does not read is kept as a step that names it. Gemini and the open-weight models
do not say when a search happened relative to the prose, so their transcripts
are marked as unordered. The report lists how many steps of each kind every
transcript holds and names the parts it did not read, since the transcripts
themselves go to storage only.

Two requests ask for more than an answer. OpenAI is asked for what each
search returned, which gives a title to each page a search returned; a model
that does not offer it is asked again without. Gemini names each page by a forwarding link
on Google's own host, so a trial asks that host where each link leads and
records the page's own address, without opening the page. A link that gives
no address stays as it is, and the pass stops at a time budget, so it can
lengthen a Gemini cell's recorded time by at most that.

**Cost.** OpenRouter and FutureSearch report what each call cost, and that
figure is recorded as it stands. Anthropic, OpenAI and Google report token and
search counts only, so the cost of their forecasts is those counts at the list
prices in the lineup. `capture.json` says which basis a figure has. The
list-price figure is an estimate: it leaves out prompt-length tiers and free
allowances, and the provider's own bill is the amount.

**FutureSearch.** Its questions are forecast one at a time. Before each one
the run reserves the most that question is expected to cost at its effort
level, the `max_cost_usd` of its lineup entry, and skips the question if the
reserve would pass `futuresearch_cap` or exceeds the account's balance. Once a
task is submitted it counts what FutureSearch billed, or the full reserve
where no bill arrives, whether or not an answer came back. The reserve is
FutureSearch's published top price and not a limit it enforces, so a task
billed above it passes the cap by the difference: keep the cap well below the
balance. The run prints the amount it counted against the cap. The high and
low efforts take turns question by question; once the cap is near, the cheaper
effort may still fit where the dearer one is skipped.

`uv run crosscast trial run --out <dir> --raw <dir>` is the same run from a
checkout that holds the sign-ins; there FutureSearch is skipped unless
`--futuresearch-cap` is given. `uv run crosscast trial report <dir>` prints
the summary of any directory of cells.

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

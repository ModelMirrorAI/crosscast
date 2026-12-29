# AGENTS.md

Instructions for AI coding agents working in this repository. `CLAUDE.md`
points here. Read this fully before doing anything.

## What this project is

CrossCast is a live AI forecasting benchmark. Models forecast binary questions
that have not resolved yet; the questions are crossed by domain, by how they
were sourced (templated, market-mirrored, bespoke) and by horizon, and every
forecast is committed to git before its question resolves. A scheduled
pipeline of GitHub Actions opens rounds, collects forecasts, resolves
questions and scores them. [README.md](README.md) describes the layout and
[docs/data-model.md](docs/data-model.md) the committed records.

There are two kinds of work. **Pipeline development** changes the package,
workflows, docs, schemas or prompts, on the branch-and-PR flow below, and never
touches `data/`. **Data production** is a pipeline run writing records under
`data/`; it never changes pipeline code and never weakens a check to get a
record through.

## The rules

- **Branch and PR.** Never commit to `main` or `staging` directly. Cut a branch
  from `staging`, open one focused PR against `staging` with a
  conventional-commit title, and say in the description what changed, why, and
  how it was checked. Every merge is a merge commit.
- **`main` is the pre-registration record.** Code and configuration reach it
  only through a promotion PR from `staging` that the maintainer approves and
  merges. Data commits land on `main` directly from the pipeline's own
  workflows and never pass through `staging`. Never create a tag or a GitHub
  Release, drafts included: a published Release is archived permanently.
- **You merge to `staging`, except where the maintainer owns the path.** Once
  the required checks are green and you have resolved the reviewers' blockers,
  merge your own PR into `staging`: every change is read again at promotion.
  A PR that touches a path in [.github/CODEOWNERS](.github/CODEOWNERS) waits
  for the maintainer instead, because a green check is weak evidence exactly
  there. Those paths are the workflows and what they may reach, the security
  posture, the gate, the model and spend configuration and prompts, the freeze
  record, and the files that instruct or review a session (this file,
  `CLAUDE.md`, `.claude/`). Leave any other change for the maintainer too when
  it could alter committed data or scores once promoted. Mark a waiting PR
  ready for review and request the maintainer's review; say in the description
  which route you took.
- **Never approve a PR.** An approval is the maintainer's record of having
  read a change.
- **Run the reviewers before you push.** `.claude/agents/` holds
  `code-reviewer` (anything under `src/`, `tests/`, `config/`, `scripts/`,
  `docs/`) and `workflow-reviewer` (anything under `.github/`, or touching
  credentials, permissions or network calls). When you merge your own PR they
  are the only review it gets. A blocker is fixed, or answered in the PR
  description; if you could not run a reviewer, say so there.
- **Freeze what a forecast or a score depends on.** A change to question
  selection, the prompts, the model lineup or the scoring carries a dated
  entry in [docs/freeze-record.md](docs/freeze-record.md) in the same PR, and
  applies from the next round to open. It reaches the round now open only to
  correct a fault, with the affected forecasts collected again and the
  originals kept. Any other fix lands at any time with no entry.
  [docs/development.md](docs/development.md) has the full table. Landed
  entries are never edited; a correction is a new entry.
- **Forecasts are committed before resolution, and failures are recorded.** A
  forecast that failed or was refused is a record with that status, never a
  missing file. Re-running a round fills only what is missing.
- **The harness writes the facts.** Timestamps, model versions, token counts,
  search counts and cost come from the provider's response, never from the
  forecaster's own words.
- **Live and backtest never mix.** Live forecasts live under
  `data/forecasts/live/`; backtest records get a folder of their own and are
  scored separately.
- **The schema is law.** Every record validates (`uv run crosscast validate
  data`). A change to a record model's fields or descriptions regenerates
  `schemas/` in the same PR.
- **No secrets anywhere.** Credentials reach a workflow from its GitHub
  environment and nowhere else. Never print one, and never write one into a
  file, a commit, a PR or an issue. Refer to an environment variable by its
  role, not its value. Bulky or third-party material (transcripts, fetched
  pages, raw responses) goes to object storage, never to git.
- **No claimed effect without an executed check.** A claim about what the
  pipeline does cites the test, command or produced record that showed it.
  Where nothing can run before promotion, say so and give the command that
  settles it afterwards.
- **You cannot start a workflow.** Dispatching, re-running and environment
  administration are the maintainer's. Compose the exact command, put it in
  the PR description, and carry on with what does not depend on it.
- **File what you find.** A problem outside your task (a stale doc, a rule
  that misled you, a missing check, access the work needed) becomes an issue
  through the feedback form, one problem per issue, and you carry on. Do not
  widen your PR to fix it and do not leave it unsaid. A label starts nothing:
  no workflow runs because an issue was opened or labelled.
  [docs/work-cycle.md](docs/work-cycle.md) says how issues are swept, ranked
  and picked; know which step of that cycle your task is.
- **Independent of fedcourtsai.** That project's design ideas may inform this
  one; its code, questions and case lists are never copied here.

## The gate

```bash
uv sync                 # once
scripts/gate.sh         # every stage, as CI runs it
scripts/gate.sh lint types test   # or only the stages your change needs
```

Stages: `lock` (the lockfile matches `pyproject.toml`), `lint`, `types`,
`test`, `data` (every record validates), `schemas` (no drift), `record` (the
freeze record is well formed). A change under `.github/` also runs
`uvx zizmor@<pinned> --persona=regular .github/workflows` and
`uvx --from actionlint-py==<pinned> actionlint`; the pinned versions are in
`.github/workflows/ci.yml`. zizmor checks what a workflow may do, actionlint
that GitHub will start it at all.

## Conventions

- Python 3.13, managed with `uv`; source in `src/crosscast/`, tests in
  `tests/`. Fully typed (`mypy --strict`); new behaviour comes with tests.
- Ids come from `crosscast.ids`, paths from `crosscast.paths`, and writes go
  through `crosscast.serialize`. Never build one by hand.
- Docs, docstrings and comments describe the current design and give the
  reason in place. No changelog and no issue numbers; `git blame` holds the
  history. `docs/freeze-record.md` is the one exception, because dated history
  is its content.
- Keep the docs in step: a change that makes any document stale updates it in
  the same PR.
- Workflow actions are pinned to full commit SHAs, each job declares its own
  least permissions, and a new workflow file needs a reason an added job on an
  existing one could not serve.
- Commit under a no-reply address. Never commit a personal or organizational
  email address.
- Put `Closes #<n>` in the PR description, then close the issue by hand when
  the PR merges into `staging`: GitHub closes it only on a merge into `main`.

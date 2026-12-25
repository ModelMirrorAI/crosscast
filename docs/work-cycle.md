# The work cycle

Development runs in a repeating cycle: **collect** what went wrong or got in
the way, **sweep** it into a ranked list, **pick**, do **one change per
item**, then **promote** the batch and check its effect. This page says what
each step reads and what it hands on. [AGENTS.md](../AGENTS.md) holds the
rules every step follows and [development.md](development.md) the branches.

## 1. Collect

Everything that needs attention becomes a GitHub issue, so there is one place
to look and nothing lives only in a session or a run log.

| Source | How it arrives | Label |
| --- | --- | --- |
| A person or a session finds a defect | The bug form | `bug` |
| A session meets a problem outside its task | The feedback form, one problem per issue | `agent-feedback` |
| A pipeline run fails, or records failed or refused forecasts | The run comments on the one open issue for that kind of failure, and opens it if none is open | `run-health` |

A new issue from either form carries `needs-triage` until a sweep has read it.
A run never opens a second issue for a failure that already has an open one:
it adds a comment with the run's link and the counts, so a recurring failure
is one issue with a history, and a quiet week is visibly quiet.

A session files feedback instead of fixing what it finds when the fix is
outside its task. It does not stay silent, and it does not widen its PR.

## 2. Sweep

One session, started weekly or on request, reads what has arrived and writes
the ranked list. It changes no code and opens no PR. It reads:

- every open issue labelled `needs-triage`, on this repository and on the site
  repository;
- comments added to open `run-health` issues since the last sweep's comment;
- scheduled workflow runs that failed since then;
- open pull requests that have waited more than a week;
- checks an issue says were due by now and have no result.

For each `needs-triage` issue it does one of four things, says which in a
comment, and removes the label: **keep** it, with a scope small enough for one
PR; **merge** it into the issue it duplicates and close it; **close** it as
already fixed, naming the merge that fixed it and checking that merge has
reached the branch the report came from; or **close** it as intended, naming
the document that says so.

## 3. Rank

The sweep ends by posting the ranked list as a new comment on the one open
issue labelled `sweep`. The latest comment is the current list; earlier ones
are its history. Each line names the issue, the size of the change, whether it
touches a path the maintainer owns, and whether it needs a freeze-record
entry. The order:

1. **The record.** Anything that could lose, alter or wrongly timestamp a
   committed forecast or outcome, or break something the freeze record
   promised.
2. **The next round.** Anything that would stop the next scheduled round from
   running or from completing.
3. **Measurement.** Scoring, question selection and analysis work on the
   current milestone.
4. **The public site.**
5. Everything else.

The list leaves out, and says why, anything another open PR already covers
and anything waiting on the maintainer or on a date.

The maintainer picks from the list. Nothing starts unpicked.

## 4. One change per item

Each picked item gets its own session, started with the issue's link, so it
needs nothing from the sweep. It cuts a branch from `staging`, opens one
focused PR, runs the reviewers, and merges into `staging` when green unless
the change touches an owned path. Its PR description ends with the **effect
check**: what should be true once the change is on `main`, and the command or
record that shows it.

## 5. Promote and check

When the picked items are on `staging`, one session opens the promotion PR
into `main`. Its description lists the merges it carries, any freeze-record
entry among them, and every effect check from their PRs. The maintainer
approves and merges it. The session then runs each effect check that can run
at once and reports what it saw on the issue; a check that has to wait for a
later round is written on its issue with its date, where the next sweep will
find it.

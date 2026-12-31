# Freeze record

The dated, append-only record of what CrossCast committed to before seeing the
outcomes it bears on. An entry lands on `main` before the forecasts it affects are
collected, and it names what was frozen: the rules that select questions, a prompt, the
model lineup, or the scoring and analysis plan.

Entries run oldest first, each under a heading of the form
`## YYYY-MM-DD · title`. A landed entry is never edited or removed. A
correction is a new entry that names the one it corrects, so the history of
every commitment stays readable in the file itself.

## 2026-12-25 · Record opened

Nothing is pre-registered. No round has opened, no question has been asked and
no forecast has been collected. The record shapes in `schemas/` are a draft at
schema version 0 and may change without an entry here until the first entry
that freezes them.

## 2026-12-31 · Draft lineup, prompts and trial questions added, none frozen

`config/lineup.toml`, the prompts under `prompts/` and the test questions in
`config/trial-questions.json` now exist so that a staging trial can rehearse a
round's forecasts. They are drafts. The lineup, the wording of every prompt,
the answer format, the list prices used to estimate cost and the settings each
forecaster runs with may all change without an entry here until an entry
freezes them. The trial questions are not round questions: no forecast of them
is committed and none is scored.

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

## 2027-01-01 · Law and courts selection rules frozen

The rules that choose a round's law and courts questions are frozen as
`docs/question-selection.md` states them in the commit that adds this entry:
the four pools and the six slots a round draws from them, and rules 1 to 11
(independent selection, pools rebuilt on the opening day, petitions admitted
by a docket entry only, the allocation across courts and where a slot a pool
cannot fill passes, a random draw on a seed committed beforehand, fixed wording
templates assigned at random, resolution from the court's own record, the
limits on questions per case, the cap on disposition questions, the rotating
slot's written reason and second reviewer, and no market sourcing).

They apply from the next round to open, which is the first. No round has
opened and no law question has been drawn. The four details that page lists
as not yet fixed (how a stated date is set, which templates fit each court
abroad, the record that defines the pool abroad, and the seed and ordering of
the draw) are not frozen here and need an entry of their own before the first
round. Nothing else is frozen by this entry either: the selection rules of
the other domains, the standing long-horizon questions, which these rules do
not cover, the prompts, the lineup and the scoring remain drafts.

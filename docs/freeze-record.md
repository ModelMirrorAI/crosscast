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

## 2027-01-01 · Law and courts draw details frozen, pool abroad redefined

This entry completes "Law and courts selection rules frozen" above and
corrects it in four places. Everything is frozen as
`docs/question-selection.md` states it in the commit that adds this entry.

That entry left four details open. They are now fixed:

1. How a stated date is set: the opening day plus 30, 60 or 120 days, chosen
   by the draw.
2. Which templates fit each court abroad: the table of templates by case,
   which also fixes the fit for the US courts and the rotating slot.
3. The record that defines the pool abroad: see the first correction.
4. The seed and the ordering of the draw: the seed is the round id, a case is
   named in one fixed form, and cases, templates and dates are each fixed by a
   SHA-256 hash of the seed and the case, so no ordering of a list matters.

The corrections:

- The pool of the courts abroad was "cases listed for judgment within 12
  months", a list these courts are not known to publish. It is now the cases
  each court's own site shows as waiting for judgment: at the UK Supreme
  Court, a hearing date that has passed and no judgment; at the Court of
  Justice of the European Union, Grand Chamber cases with an Advocate
  General's opinion and no judgment; at the International Court of Justice,
  hearings closed on the current phase and no decision on it.
- Rule 5 had the seed "committed to this repository before the draw". The
  seed is now the round id, which nobody chooses.
- Rule 4 counts only the cases a pool can draw, and rule 9's cap is half the
  round's law questions rounded down.
- A template already used by an open question on a case does not fit that
  case again, and a timing question on a case that ends without a decision
  resolves No.

Not checked when this entry was written: that each foreign court's site shows
these facts for a pending case in a form a pool can be built from, above all
the Grand Chamber assignment at the Court of Justice. Building each pool once
before the first round settles it, and a fault found then needs a correcting
entry. No code implements the draw yet.

These rules apply from the next round to open, which is the first. No round
has opened and no law question has been drawn.

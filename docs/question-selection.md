# Question selection

How the questions of a round are chosen. A rule here is in force once an entry
in [freeze-record.md](freeze-record.md) freezes it, and applies from the next
round to open. This page holds the rules for the law and courts questions a
round draws; the other domains are added here as their rules are frozen.
Standing long-horizon questions, fixed once for all rounds, are not drawn and
these rules do not cover them.

## Law and courts

Every law question a round draws comes from a court's own record. A round has
six slots, spread across courts so that no single court's habits decide the
domain's score.

| Slots per round | Pool, rebuilt on the day the round opens |
| --- | --- |
| 2, US Supreme Court | Cases granted and not yet decided, and pending petitions the Court has relisted at least once or referred to the Solicitor General for the government's views |
| 1, US federal appeals courts | Cases pending before a full appeals court sitting en banc |
| 2, courts abroad | Cases awaiting judgment at the UK Supreme Court, the Court of Justice of the European Union or the International Court of Justice, as [the pool abroad](#the-pool-abroad) defines for each court |
| 1, rotating | One named trial-court case or regulator's enforcement action |

### Rules

1. **Independent process.** Cases are found by running the pool filters above
   on primary court sources. Nobody selecting questions reads another
   forecasting project's case lists, events or forecasts. The same case may
   appear elsewhere, because others follow the same courts; what is
   independent is the selection.
2. **Fixed pools.** On the day a round opens, each court's pool is rebuilt from
   that court's own records, as the table sets out.
3. **Petitions enter by a docket entry only.** A Supreme Court petition joins
   the pool when the Court has relisted it at least once or has asked the
   Solicitor General for the government's views, and leaves it when the Court
   disposes of it. All of these are docket entries, so no judgement is
   involved.
4. **Allocation across courts.** Each round takes 2 cases from the US Supreme
   Court, 1 from the appeals courts and 2 from the courts abroad. When a pool
   has fewer cases it can draw than its slots, once cases at rule 8's limit are
   set aside, each slot it cannot fill passes to the
   appeals courts, then to the courts abroad, then to the US Supreme Court,
   skipping the pool it came from. A slot no pool can fill stays empty, and
   the round's record says so.
5. **Random draw.** Within each pool, cases are drawn by
   [the draw](#the-seed-and-the-draw) from a seed that is fixed before any
   pool is rebuilt and that nobody chooses. Nobody picks these cases by hand.
6. **Fixed wording templates, assigned at random.** The templates are
   disposition (the court reverses or vacates, in whole or in part, against
   affirming), timing (decided by a stated date), margin (decided with three
   or fewer dissents) and, for petitions, grant by a stated date. Each drawn
   case gets one template at random from those that fit it. How an unusual
   outcome maps to an answer is written down before the draw: a dismissal
   counts as not reversed, and consolidated cases count once. Cases take their
   templates in the draw order [the draw](#the-seed-and-the-draw) sets.
7. **Official resolution.** Every question resolves from an opinion, order
   list or docket entry on the court's own site, and the link is recorded
   with the outcome.
8. **Limits per case.** A round asks at most one question about a case,
   and at most two questions about the same case are open at any time.
9. **Base-rate balance.** No more than half of a round's law questions, the
   rotating slot included, use the disposition template: the cap is half the
   number of law questions the round asks, rounded down. Once it is reached, the
   disposition template is no longer among those a later case can be given.
   The Supreme Court reverses most cases it hears, so a forecaster could
   otherwise score well by always saying reverse.
10. **The rotating slot carries a written reason.** Trial courts and
    regulators have no pool small enough to draw from, so that case is chosen,
    the reason is recorded with the question, and a second reviewer confirms
    that the question is unambiguous and still open. It uses a fixed wording
    template like any other.
11. **No market sourcing.** No law question is chosen because a prediction
    market lists it.

The Supreme Court issues almost no merits decisions from July to September.
In those rounds its pool holds mostly petitions waiting for the first
conference of the new term, and rule 4 passes on any slot it cannot fill.

### The pool abroad

A case is in the pool when the court's own site shows it is waiting for
judgment, as below. It leaves the pool when the court decides it or disposes
of it in any other way, such as a withdrawal or removal from the register.

| Court | A case is in the pool when |
| --- | --- |
| UK Supreme Court | The court's site gives a hearing date that has passed and no judgment has been handed down |
| Court of Justice of the European Union | It is assigned to the Grand Chamber, an Advocate General's opinion has been delivered, and no judgment has been delivered |
| International Court of Justice | Public hearings on the phase now before the Court have closed and the Court has not delivered its judgment or advisory opinion on that phase |

### Which templates fit which case

| Case | Templates that fit |
| --- | --- |
| US Supreme Court, granted case | Disposition, timing, margin |
| US Supreme Court, pending petition | Grant |
| US appeals court sitting en banc | Disposition, timing |
| UK Supreme Court | Disposition (the appeal is allowed, in whole or in part), timing |
| Court of Justice of the European Union, appeal against a General Court decision | Disposition (the decision is set aside, in whole or in part), timing |
| Court of Justice of the European Union, any other case | Timing |
| International Court of Justice | Timing |
| Rotating slot | Any of the four |

Margin is asked only of the US Supreme Court, because "three or fewer
dissents" is set for its bench of nine. Where a case has no judgment below for
the court to reverse, it takes the timing template only.

A template already used by an open question on the same case does not fit
that case again. A case left with no template is set aside like a case at rule
8's limit.

A timing question resolves Yes only if the court delivers its decision in the
case by the stated date. A case that ends any other way resolves No.

### The stated date

The date in a timing or grant question is the round's opening day plus 30, 60
or 120 days, one of the three chosen by the draw below. Nobody sets a date
after seeing the case.

### The seed and the draw

The seed of a round is its round id, such as `r-2027-01-15`, which follows
from the opening day. Rounds open every two weeks, so the seed is known
long before any pool is rebuilt and nobody chooses it. Each choice the rules leave to chance is then fixed by a SHA-256
hash of the seed and the case, so anyone can recompute it.

- **Identifying a case.** A case is named by a court id and its number in one
  fixed form: lower case, with every run of characters other than letters and
  digits turned into one hyphen and none at either end. Joined or consolidated
  cases are named by the number the court lists first.

  | Court | Court id | Number | Example |
  | --- | --- | --- | --- |
  | US Supreme Court | `scotus` | The docket number | `25-1234` |
  | US appeals court sitting en banc | `ca1` to `ca11`, `cadc`, `cafc` | That circuit's docket number | `23-15087` |
  | UK Supreme Court | `uksc` | The case ID | `uksc-2026-0099` |
  | Court of Justice of the European Union | `cjeu` | The case number, without a letter suffix | `c-123-25` |
  | International Court of Justice | `icj` | The General List number | `192` |

- **The hash.** The text `<seed>:<purpose>:<court id>:<number>` is encoded as
  UTF-8 and hashed with SHA-256, and the 32 bytes are read as one whole
  number, most significant byte first. For seed `r-2027-01-15`, purpose `case`
  and case `scotus`, `25-1234`, the text is
  `r-2027-01-15:case:scotus:25-1234` and the hash in hexadecimal is
  `916b2a28d6ca3433e0627edda9024cc6ea51c1dc67156c4ca36ca6b3d9551073`.
- **Drawing cases.** Each case in a pool is ranked by its hash with purpose
  `case`, lowest number first, and the slots take cases from the top. All the
  en banc cases form one pool, and so do the three courts abroad. A case that
  is set aside is passed over and the next in rank is taken.
- **Draw order.** Cases take templates in this order: US Supreme Court,
  appeals courts, courts abroad, and by rank within each. A case drawn for a
  slot passed on under rule 4 is ordered with the pool it was drawn from.
- **Choosing a template.** The templates that fit a case, less disposition
  once rule 9's cap is reached, are numbered from 0 in the order the table
  above gives them. The case takes the one numbered `h mod n`, where `h` is
  its hash with purpose `template` and `n` is how many fit. In the example,
  with all three fitting, that is 0, disposition.
- **Choosing a date.** The same way with purpose `date`, over 30, 60 and 120
  days numbered from 0. In the example that is 2, so 120 days.
- **The rotating slot is not drawn.** Its case, template and date are chosen
  under rule 10 and recorded with the written reason. It is chosen after the
  drawn cases have their templates, and it may take the disposition template
  only while rule 9's cap allows.

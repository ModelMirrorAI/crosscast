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
| 2, courts abroad | Cases listed for judgment within 12 months at the UK Supreme Court, the Court of Justice of the European Union or the International Court of Justice |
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
   has fewer cases than its slots, each slot it cannot fill passes to the
   appeals courts, then to the courts abroad, then to the US Supreme Court,
   skipping the pool it came from. A slot no pool can fill stays empty, and
   the round's record says so.
5. **Random draw.** Within each pool, cases are drawn with a random seed that
   is committed to this repository before the draw. Nobody picks these cases
   by hand.
6. **Fixed wording templates, assigned at random.** The templates are
   disposition (the court reverses or vacates, in whole or in part, against
   affirming), timing (decided by a stated date), margin (decided with three
   or fewer dissents) and, for petitions, grant by a stated date. Each drawn
   case gets one template at random from those that fit it. How an unusual
   outcome maps to an answer is written down before the draw: a dismissal
   counts as not reversed, and consolidated cases count once. Cases take their
   templates in the order they were drawn.
7. **Official resolution.** Every question resolves from an opinion, order
   list or docket entry on the court's own site, and the link is recorded
   with the outcome.
8. **Limits per case.** A round asks at most one question about a case,
   and at most two questions about the same case are open at any time.
9. **Base-rate balance.** No more than half of a round's law questions, the
   rotating slot included, use the disposition template. Once half do, the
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

### Not yet fixed

Four details are settled by a later freeze-record entry before the first round
opens: how the stated date of a timing or grant question is set, which
templates fit each court abroad, which published record defines "listed for
judgment within 12 months" at each court abroad, and where the seed is
committed and how the pool is ordered for the draw.

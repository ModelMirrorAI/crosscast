# Data model

Small, public records live in git under `data/`. Each is a JSON file with a
model in `src/crosscast/models.py` and a generated schema in `schemas/`.
`crosscast validate data` checks that every file is a known record, sits where
its ids say it should, and parses against its model.

The shapes are a draft at schema version 0 until the freeze record says
otherwise.

## Questions

```
data/questions/<question_id>/
  question.json   the question as it stood when its round opened
  outcome.json    how it resolved, once it has
```

A question carries its domain, sourcing type and horizon, the text every
forecaster receives, and the resolution criteria and source written before the
round opens. `event_group` ties together questions about one underlying event.

## Forecasts

```
data/forecasts/live/<question_id>/<forecaster>/<setup>/<round_id>/
  forecast.json      probability, status, model and code version, timestamp
  final_message.md   the forecaster's full final message
  sources.json       search queries and the pages listed or cited
  usage.json         tokens, searches, cost and latency
```

- `forecaster` is the leaderboard row: a model line or a forecasting service.
  `forecast.json` records the exact pinned version that answered.
- `setup` is the tools the forecaster ran with: `native`, `tools-off`,
  `host-search`, `reference-harness` or `service`.
- `round_id` is the round the forecast was made in. A long question is
  forecast again in later rounds, so one question can hold several rounds per
  forecaster; the forecast in the question's own round is the headline one.
- `status` is `ok`, `failed` or `refused`. A forecast that did not produce a
  usable answer is still a record, with no probability. An `ok` forecast needs
  its final message and usage beside it.

Backtest records get a sibling folder to `live`, so the two arms are never
scored together.

## Ids

| Id | Form | Example |
| --- | --- | --- |
| Question | `q-` and a lowercase slug | `q-fed-funds-rate-2027-03` |
| Round | `r-` and the opening date | `r-2027-01-04` |
| Forecaster | lowercase slug | `openai-flagship` |

## Outside git

The normalized transcript of each forecast (one ordered list of steps in the
same shape for every provider, built from the raw response), the text of every cited page and
the provider's raw response, with the request sent for it, are held in private
object storage.
`forecast.json` carries the SHA-256 of the stored request and response, from
which the transcript can be built again, so the committed record vouches for
a file it does not contain.

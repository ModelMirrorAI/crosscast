"""A staging trial: real forecasts of a few test questions by every forecaster.

A trial rehearses a round's collection step against the staging sign-ins. It
shows which models the accounts can reach, what each provider's response
carries, and what a forecast costs. Its forecasts are written in the committed
record shapes, but under an output directory and never under ``data/``: they
are rehearsals, and no score is ever computed from them.

Every forecaster and question pair yields a cell, whatever happened. A call
that was refused, failed or returned nothing usable is a forecast with that
status and the reason beside it.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from crosscast import answer, ids, paths, serialize
from crosscast import transcript as transcripts
from crosscast.lineup import Forecaster, Kind, Provider
from crosscast.models import Forecast, Question, Setup, Sources, Status, Usage
from crosscast.runners import anthropic, futuresearch, google, openai, openrouter
from crosscast.runners.base import CapReached, Context, Reply

DETAIL_LIMIT = 400
# Never printed, whatever a provider's error message quotes back.
SECRET_NAMES = ("FUTURESEARCH_API_KEY", "ACTIONS_ID_TOKEN_REQUEST_TOKEN")
# Tokens the run mints are in no environment variable, so they are struck by shape.
_TOKEN = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]*|Bearer\s+\S+|\bsk-[\w-]{8,}", re.IGNORECASE)

ChatRunner = Callable[[Forecaster, Setup, str, Context], Reply]
DecisionRunner = Callable[[Forecaster, str, str, Context], Reply]

CHAT: dict[Provider, ChatRunner] = {
    Provider.ANTHROPIC: anthropic.chat,
    Provider.OPENAI: openai.chat,
    Provider.GOOGLE: google.chat,
    Provider.OPENROUTER: openrouter.chat,
}
DECISION: dict[Provider, DecisionRunner] = {
    Provider.OPENAI: openai.decide,
    Provider.GOOGLE: google.decide,
    Provider.OPENROUTER: openrouter.decide,
}


class Capture(BaseModel):
    """What a trial learned from one call beyond the forecast itself."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    detail: str | None
    cost_basis: Literal["provider", "list-price", "none"]
    queries: int
    sources: int
    # None where the response marks no source as cited at all.
    cited: int | None
    page_text: bool
    reasoning_summary: bool
    # The kinds of part the response held and how many of each, where the
    # runner counts them: it shows a kind of part the reader does not yet read.
    shape: dict[str, int] = Field(default_factory=dict)
    # How many steps of each kind the transcript built from the response
    # holds; empty where none could be built.
    steps: dict[str, int] = Field(default_factory=dict)
    # What each step of kind ``other`` names: a part the transcript does not read.
    unread: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class Prompts:
    forecast: str
    decision_state: str
    decision_statement: str

    @classmethod
    def load(cls, directory: Path) -> Prompts:
        def read(name: str) -> str:
            return (directory / name).read_text(encoding="utf-8").strip()

        return cls(
            forecast=read(paths.FORECAST_PROMPT),
            decision_state=read(paths.DECISION_STATE_PROMPT),
            decision_statement=read(paths.DECISION_STATEMENT_PROMPT),
        )

    def fill(self, template: str, question: Question, ctx: Context) -> str:
        return template.format(
            today=ctx.today.isoformat(),
            text=question.text,
            resolution_criteria=question.resolution_criteria,
            resolution_source=question.resolution_source,
            resolves_by=question.resolves_by.isoformat(),
        )


@dataclass(frozen=True)
class Cell:
    forecast: Forecast
    capture: Capture
    usage: Usage | None


def load_questions(path: Path) -> list[Question]:
    return TypeAdapter(list[Question]).validate_json(path.read_text(encoding="utf-8"))


def describe(error: Exception, env: Mapping[str, str]) -> str:
    """Why a call failed: the kind of error, its HTTP status and what the provider said.

    The provider's message is kept because it is what tells a model the account
    may not use from a model that does not exist. Credentials travel in headers
    and never in an error body, and any secret value is struck out regardless.
    """
    status = getattr(error, "status_code", None)
    parts = [type(error).__name__]
    if isinstance(status, int):
        parts.append(f"HTTP {status}")
    message = " ".join(str(error).split())
    for name in SECRET_NAMES:
        if env.get(name):
            message = message.replace(env[name], "[secret]")
    message = _TOKEN.sub("[secret]", message)
    if message:
        parts.append(message[:DETAIL_LIMIT])
    return ", ".join(parts)


def _call(
    forecaster: Forecaster, setup: Setup, question: Question, prompts: Prompts, ctx: Context
) -> Reply:
    if forecaster.kind is Kind.SERVICE:
        return futuresearch.forecast(forecaster, question, ctx)
    if forecaster.kind is Kind.DECISION:
        state = prompts.fill(prompts.decision_state, question, ctx)
        return DECISION[forecaster.provider](forecaster, state, prompts.decision_statement, ctx)
    prompt = prompts.fill(prompts.forecast, question, ctx)
    return CHAT[forecaster.provider](forecaster, setup, prompt, ctx)


def _settle(
    forecaster: Forecaster, reply: Reply
) -> tuple[Status, float | None, str | None, answer.Answer | None]:
    """The status, probability and failure detail a reply amounts to."""
    if reply.refused:
        return Status.REFUSED, None, "the provider refused to answer", None
    if forecaster.kind is not Kind.CHAT:
        if reply.probability is None or not 0.0 <= reply.probability <= 1.0:
            return Status.FAILED, None, "the response carries no usable probability", None
        return Status.OK, reply.probability, None, None
    try:
        parsed = answer.parse(reply.final_message)
    except answer.AnswerError as error:
        return Status.FAILED, None, str(error), None
    return Status.OK, parsed.probability, None, parsed


def _plain(value: dict[str, Any]) -> dict[str, Any]:
    """A request as plain JSON, with anything JSON has no form for written as text.

    A request is recorded for reference, so a value in it that cannot be
    written never costs the forecast it was sent for.
    """
    try:
        plain: dict[str, Any] = json.loads(json.dumps(value, default=str))
    except (TypeError, ValueError):
        return {"unwritable": repr(value)}
    return plain


def _transcribe(
    forecaster: Forecaster, stored: str, directory: Path
) -> tuple[dict[str, int], list[str]]:
    """Write the transcript of a stored call beside it; count its steps and name the unread.

    The transcript is read from the stored text, so it holds what a later
    reading of the same file would. It is an aid built once the forecast is
    written, and a response it cannot read leaves no transcript and no failure.
    """
    path = directory / paths.TRANSCRIPT_FILE
    try:
        built = transcripts.build(forecaster.provider, forecaster.kind, json.loads(stored))
        serialize.write(path, built)
    except Exception:
        # Half a transcript is worse than none.
        path.unlink(missing_ok=True)
        return {}, []
    unread = sorted({step.note or "" for step in built.steps if step.kind == "other"})
    return dict(Counter(step.kind for step in built.steps)), unread


def run_cell(
    forecaster: Forecaster,
    setup: Setup,
    question: Question,
    prompts: Prompts,
    ctx: Context,
    *,
    code_version: str,
    out: Path,
    raw: Path,
) -> Cell:
    """Make one forecast and write its cell; a failure is written, never raised."""
    try:
        return _run_cell(
            forecaster, setup, question, prompts, ctx, code_version=code_version, out=out, raw=raw
        )
    except Exception as error:
        # A reply that cannot be recorded is still a forecast that failed, and
        # the questions after it in the lane still get their turn.
        forecast = Forecast(
            question_id=question.question_id,
            round_id=ids.round_id(ctx.today),
            forecaster=forecaster.id,
            model_version=forecaster.model,
            setup=setup,
            code_version=code_version,
            status=Status.FAILED,
            created_at=datetime.now(UTC),
        )
        capture = Capture(
            detail=f"the reply could not be recorded: {describe(error, ctx.env)}",
            cost_basis="none",
            queries=0,
            sources=0,
            cited=0,
            page_text=False,
            reasoning_summary=False,
        )
        cell = paths.cell_dir(out, question.question_id, forecaster.id, setup, forecast.round_id)
        serialize.write(cell / paths.FORECAST_FILE, forecast)
        serialize.write(cell / paths.CAPTURE_FILE, capture)
        return Cell(forecast=forecast, capture=capture, usage=None)


def _run_cell(
    forecaster: Forecaster,
    setup: Setup,
    question: Question,
    prompts: Prompts,
    ctx: Context,
    *,
    code_version: str,
    out: Path,
    raw: Path,
) -> Cell:
    round_id = ids.round_id(ctx.today)
    started = ctx.clock()
    reply: Reply | None = None
    parsed: answer.Answer | None = None
    status, probability = Status.FAILED, None
    try:
        reply = _call(forecaster, setup, question, prompts, ctx)
        status, probability, detail, parsed = _settle(forecaster, reply)
    except CapReached as error:
        detail = str(error)
    except Exception as error:
        # A trial exists to find out what fails, so every failure is a record.
        detail = describe(error, ctx.env)
    latency = ctx.clock() - started

    cell = paths.cell_dir(out, question.question_id, forecaster.id, setup, round_id)
    usage = None
    stored_hash = None
    basis: Literal["provider", "list-price", "none"] = "none"
    capture = Capture(
        detail=detail,
        cost_basis=basis,
        queries=0,
        sources=0,
        cited=0,
        page_text=False,
        reasoning_summary=False,
    )
    if reply is not None:
        if reply.cost_usd is not None:
            cost, basis = reply.cost_usd, "provider"
        elif forecaster.price is not None:
            cost, basis = forecaster.price.cost(reply.billable), "list-price"
        else:
            cost, basis = 0.0, "none"
        usage = Usage(
            tokens=reply.tokens,
            search_count=reply.search_count,
            cost_usd=cost,
            latency_seconds=latency,
        )
        capture = Capture(
            detail=detail,
            cost_basis=basis,
            queries=len(reply.queries),
            sources=len(reply.sources),
            cited=(
                sum(source.cited for source in reply.sources) if reply.marks_citations else None
            ),
            page_text=reply.page_text,
            reasoning_summary=reply.reasoning_summary,
            shape=reply.shape,
        )
        # The request and the call's ids sit beside the response, because no
        # response repeats them and nothing else holds them once the run ends.
        response = serialize.dumps(
            {"request": _plain(reply.request), "call": _plain(reply.call), "response": reply.raw}
        )
        stored_hash = hashlib.sha256(response.encode("utf-8")).hexdigest()
        response_file = (
            paths.cell_dir(raw, question.question_id, forecaster.id, setup, round_id)
            / paths.RESPONSE_FILE
        )
        response_file.parent.mkdir(parents=True, exist_ok=True)
        response_file.write_text(response, encoding="utf-8")
        serialize.write(cell / paths.USAGE_FILE, usage)
        serialize.write(
            cell / paths.SOURCES_FILE, Sources(queries=reply.queries, sources=reply.sources)
        )
        if reply.final_message:
            (cell / paths.FINAL_MESSAGE_FILE).write_text(
                reply.final_message.rstrip() + "\n", encoding="utf-8"
            )

    forecast = Forecast(
        question_id=question.question_id,
        round_id=round_id,
        forecaster=forecaster.id,
        # Where nothing answered, the model that was asked for stands in.
        model_version=reply.model_version if reply is not None else forecaster.model,
        setup=setup,
        code_version=code_version,
        status=status,
        probability=probability,
        summary=parsed.summary if parsed else None,
        key_factors=parsed.key_factors if parsed else [],
        created_at=datetime.now(UTC),
        transcript_sha256=stored_hash,
    )
    serialize.write(cell / paths.FORECAST_FILE, forecast)
    serialize.write(cell / paths.CAPTURE_FILE, capture)
    if reply is not None:
        # Last, once the forecast and everything recorded about it is written.
        steps, unread = _transcribe(forecaster, response, response_file.parent)
        if steps:
            capture = capture.model_copy(update={"steps": steps, "unread": unread})
            serialize.write(cell / paths.CAPTURE_FILE, capture)
    return Cell(forecast=forecast, capture=capture, usage=usage)


def run(
    forecasters: Iterable[Forecaster],
    questions: list[Question],
    prompts: Prompts,
    ctx: Context,
    *,
    code_version: str,
    out: Path,
    raw: Path,
    workers: int,
) -> list[Cell]:
    """Forecast every question with every forecaster, under each of its setups.

    Forecasters run side by side and each takes its questions in turn.
    Services share one lane and go question by question, so that a spend cap
    reached part-way leaves every service with the same questions answered.
    """
    lanes: list[list[tuple[Forecaster, Setup, Question]]] = []
    service: list[tuple[Forecaster, Setup, Question]] = []
    listed = list(forecasters)
    for forecaster in listed:
        if forecaster.kind is not Kind.SERVICE:
            lanes.append([(forecaster, s, q) for q in questions for s in forecaster.setups])
    for question in questions:
        service.extend(
            (forecaster, setup, question)
            for forecaster in listed
            if forecaster.kind is Kind.SERVICE
            for setup in forecaster.setups
        )
    if service:
        lanes.append(service)

    def work(lane: list[tuple[Forecaster, Setup, Question]]) -> list[Cell]:
        return [
            run_cell(f, s, q, prompts, ctx, code_version=code_version, out=out, raw=raw)
            for f, s, q in lane
        ]

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return [cell for cells in pool.map(work, lanes) for cell in cells]


def read_cells(roots: Iterable[Path]) -> list[Cell]:
    """Every cell written under ``roots``, in path order."""
    cells: list[Cell] = []
    for root in roots:
        for path in sorted(root.rglob(paths.FORECAST_FILE)):
            usage_file = path.parent / paths.USAGE_FILE
            cells.append(
                Cell(
                    forecast=Forecast.model_validate_json(path.read_text(encoding="utf-8")),
                    capture=Capture.model_validate_json(
                        (path.parent / paths.CAPTURE_FILE).read_text(encoding="utf-8")
                    ),
                    usage=Usage.model_validate_json(usage_file.read_text(encoding="utf-8"))
                    if usage_file.is_file()
                    else None,
                )
            )
    return cells


_COLUMNS = (
    "Forecaster",
    "Setup",
    "Model version",
    "Ok",
    "Probabilities",
    "Cost each, $",
    "Cost basis",
    "Seconds each",
    "Searches each",
    "Queries",
    "Sources",
    "Cited",
    "Page text",
    "Reasoning",
)


def _mean(values: list[float]) -> str:
    return f"{sum(values) / len(values):.2f}" if values else "-"


def _yes(flag: bool) -> str:
    return "yes" if flag else "no"


def report(cells: list[Cell]) -> str:
    """A Markdown summary: one row per forecaster and setup, then every failure."""
    groups: dict[tuple[str, str], list[Cell]] = {}
    for cell in cells:
        groups.setdefault((cell.forecast.forecaster, cell.forecast.setup.value), []).append(cell)
    lines = [
        "| " + " | ".join(_COLUMNS) + " |",
        "| " + " | ".join("---" for _ in _COLUMNS) + " |",
    ]
    total = 0.0
    for (forecaster, setup), group in sorted(groups.items()):
        answered = [cell for cell in group if cell.usage is not None]
        usages = [cell.usage for cell in group if cell.usage is not None]
        ok = [cell for cell in group if cell.forecast.status is Status.OK]
        total += sum(usage.cost_usd for usage in usages)
        probabilities = ", ".join(f"{cell.forecast.probability:.2f}" for cell in ok) or "-"
        versions = sorted({cell.forecast.model_version for cell in group})
        lines.append(
            f"| {forecaster} | {setup} | {', '.join(versions)} | {len(ok)}/{len(group)} "
            f"| {probabilities} "
            f"| {_mean([usage.cost_usd for usage in usages])} "
            f"| {', '.join(sorted({cell.capture.cost_basis for cell in answered})) or '-'} "
            f"| {_mean([usage.latency_seconds for usage in usages])} "
            f"| {_mean([float(usage.search_count) for usage in usages])} "
            f"| {_yes(any(cell.capture.queries for cell in answered))} "
            f"| {_mean([float(cell.capture.sources) for cell in answered])} "
            f"| {_mean([float(c.capture.cited) for c in answered if c.capture.cited is not None])} "
            f"| {_yes(any(cell.capture.page_text for cell in answered))} "
            f"| {_yes(any(cell.capture.reasoning_summary for cell in answered))} |"
        )
    lines.append("")
    lines.append(f"Recorded cost of every call: ${total:.2f}.")
    failures = [cell for cell in cells if cell.forecast.status is not Status.OK]
    if failures:
        lines.extend(["", "Not ok:", ""])
        lines.extend(
            f"- {cell.forecast.forecaster} / {cell.forecast.setup.value} / "
            f"{cell.forecast.question_id}: {cell.forecast.status.value}, "
            f"`{(cell.capture.detail or '').replace('`', chr(39))}`"
            for cell in failures
        )
    shaped = [cell for cell in cells if cell.capture.shape]
    if shaped:
        # The counts are in the artifact too, which not every reader can open.
        lines.extend(["", "Response parts:", ""])
        lines.extend(
            f"- {cell.forecast.forecaster} / {cell.forecast.setup.value} / "
            f"{cell.forecast.question_id}: "
            + ", ".join(f"`{name}` {count}" for name, count in sorted(cell.capture.shape.items()))
            for cell in shaped
        )
    stepped = [cell for cell in cells if cell.capture.steps]
    if stepped:
        # The transcripts go to object storage only, so their outline is shown here.
        lines.extend(["", "Transcript steps:", ""])
        lines.extend(
            f"- {cell.forecast.forecaster} / {cell.forecast.setup.value} / "
            f"{cell.forecast.question_id}: "
            + ", ".join(f"`{name}` {count}" for name, count in sorted(cell.capture.steps.items()))
            + (
                " (not read: " + ", ".join(f"`{name}`" for name in cell.capture.unread) + ")"
                if cell.capture.unread
                else ""
            )
            for cell in stepped
        )
    return "\n".join(lines) + "\n"

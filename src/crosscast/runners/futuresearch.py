"""FutureSearch's forecast operation: one question, submitted and polled to its result.

A forecast is a task that runs for minutes. It is submitted, polled until it
ends, and its billed cost is read once FutureSearch has settled it. The spend
cap is reserved before the task is submitted and settled whatever the submit
call and everything after it does, so a task that may have been started
always counts against the cap.
"""

from __future__ import annotations

from typing import Any

import httpx

from crosscast import signin
from crosscast.lineup import Forecaster
from crosscast.models import Question
from crosscast.runners.base import CallError, CapReached, Context, Reply, number

TASK = "Forecast the probability that the question resolves yes."
POLL_SECONDS = 15.0
# The longest a task is waited for; FutureSearch quotes ten minutes at high effort.
MAX_WAIT_SECONDS = 1500.0
# A bill can settle minutes after its task ends, so it is waited for as long again.
COST_POLLS = 24
_ENDED = {"completed", "failed", "revoked"}


def _call(ctx: Context, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    key = ctx.env.get("FUTURESEARCH_API_KEY", "")
    if not key:
        raise CallError("FutureSearch", None, "FUTURESEARCH_API_KEY is not set")
    response = ctx.http.request(
        method,
        f"{signin.FUTURESEARCH_API}{path}",
        json=body,
        headers={"Authorization": f"Bearer {key}"},
        timeout=60.0,
    )
    try:
        data = response.json()
    except ValueError:
        data = None
    if response.status_code >= 300:
        detail = data.get("detail") or data.get("message") if isinstance(data, dict) else None
        message = detail if isinstance(detail, str) else ""
        raise CallError(f"FutureSearch {method} {path}", response.status_code, message)
    return data


def _settled_cost(ctx: Context, task_id: str) -> float | None:
    for attempt in range(COST_POLLS):
        if attempt:
            ctx.sleep(POLL_SECONDS)
        try:
            cost = _call(ctx, "GET", f"/tasks/{task_id}/cost")
        except CallError:
            continue
        if not isinstance(cost, dict):
            continue
        dollars = cost.get("cost_dollars")
        if cost.get("status") == "settled" and isinstance(dollars, int | float):
            return float(dollars)
    return None


def _balance(ctx: Context) -> float | None:
    billing = _call(ctx, "GET", "/billing")
    balance = billing.get("current_balance_dollars") if isinstance(billing, dict) else None
    return float(balance) if number(balance) else None


def _drawn(ctx: Context, before: float | None) -> float | None:
    """What left the balance since ``before``, where the task's own bill never settled.

    Questions are forecast one at a time, so the fall in the balance across
    one task is that task's charge. No fall means the charge has not landed
    yet, which says nothing about its size.
    """
    if before is None:
        return None
    try:
        after = _balance(ctx)
    except (CallError, httpx.HTTPError):
        return None
    if after is None or after >= before:
        return None
    return round(before - after, 4)


def forecast(forecaster: Forecaster, question: Question, ctx: Context) -> Reply:
    worst_case = forecaster.number("max_cost_usd", 5.0)
    if ctx.cap is None:
        raise CapReached("not run: FutureSearch is called only under a spend cap")
    ctx.cap.reserve(worst_case)
    try:
        balance = _balance(ctx)
        if balance is not None and balance < worst_case:
            raise CapReached(
                f"not run: the balance is below the ${worst_case:.2f} one question can cost"
            )
        session = _call(ctx, "POST", "/sessions", {"name": f"crosscast-{question.question_id}"})
        session_id = session["session_id"]
    except BaseException:
        # Nothing was started, so nothing is owed.
        ctx.cap.release(worst_case)
        raise

    row = {
        "question": question.text,
        "resolution_criteria": question.resolution_criteria,
        "resolution_date": question.resolves_by.isoformat(),
        "background": f"Resolution source: {question.resolution_source}",
    }
    cost: float | None = None
    body = {
        "input": [row],
        "task": TASK,
        "forecast_type": "binary",
        "session_id": session_id,
        "effort_level": forecaster.text("effort", "high"),
        "world_model": forecaster.text("world_model", "off"),
    }
    try:
        # From here a task may exist whatever the submit call reports back, so
        # every way out settles: at the bill, or at the full reserve without one.
        submitted = _call(ctx, "POST", "/operations/forecast", body)
        task_id = str(submitted["task_id"])
        status = _wait(ctx, task_id)
        result = _call(ctx, "GET", f"/tasks/{task_id}/result")
        cost = _settled_cost(ctx, task_id)
        if cost is None:
            cost = _drawn(ctx, balance)
    finally:
        ctx.cap.settle(cost, worst_case)
    reply = read(status, result, cost, forecaster.model)
    reply.request = body
    reply.call = {"session_id": session_id, "task_id": task_id}
    return reply


def _wait(ctx: Context, task_id: str) -> dict[str, Any]:
    deadline = ctx.clock() + MAX_WAIT_SECONDS
    while True:
        status = _call(ctx, "GET", f"/tasks/{task_id}/status")
        if status.get("status") in _ENDED:
            if status.get("status") != "completed":
                error = status.get("error")
                raise CallError(
                    "FutureSearch task",
                    None,
                    f"{status.get('status')}: {error or 'no reason given'}",
                )
            return dict(status)
        if ctx.clock() >= deadline:
            # Stop the task, so that it does not go on spending after the run.
            _call(ctx, "POST", f"/tasks/{task_id}/cancel")
            raise CallError("FutureSearch task", None, "still running at the time limit; cancelled")
        ctx.sleep(POLL_SECONDS)


def read(status: dict[str, Any], result: dict[str, Any], cost: float | None, model: str) -> Reply:
    # FutureSearch names no model or version, so the effort label stands as the version.
    reply = Reply(model_version=model, raw={"status": status, "result": result, "cost_usd": cost})
    rows = result.get("data")
    row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else {}
    probability = row.get("probability")
    # FutureSearch documents whole percent, from 3 to 97. A value under 1
    # would be a fraction instead, and is left unread rather than guessed at.
    if number(probability) and probability >= 1:
        reply.probability = float(probability) / 100.0
    rationale = row.get("rationale")
    reply.final_message = rationale if isinstance(rationale, str) else ""
    reply.cost_usd = cost
    return reply

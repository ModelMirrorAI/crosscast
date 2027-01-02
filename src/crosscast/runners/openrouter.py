"""Open-weight models and hosted decision models, through OpenRouter.

OpenRouter's federated token lasts fifteen minutes, so every call exchanges a
fresh one. Its responses carry the cost of the call, which is recorded as it
stands.
"""

from __future__ import annotations

from typing import Any

from crosscast import signin
from crosscast.lineup import Forecaster
from crosscast.models import Setup
from crosscast.runners.base import (
    CALL_TIMEOUT_SECONDS,
    CallError,
    Context,
    Reply,
    ints,
    merge_sources,
    number,
)

QUESTION_NAME = "forecast"


def _post(path: str, body: dict[str, Any], ctx: Context) -> dict[str, Any]:
    token = signin.openrouter_token(ctx.env, ctx.http)
    response = ctx.http.post(
        f"{signin.OPENROUTER_API}{path}",
        json=body,
        headers={"Authorization": f"Bearer {token}"},
        timeout=CALL_TIMEOUT_SECONDS,
    )
    try:
        data = response.json()
    except ValueError:
        data = None
    error = data.get("error") if isinstance(data, dict) else None
    if response.status_code != 200 or error or not isinstance(data, dict):
        message = error.get("message") if isinstance(error, dict) else None
        raise CallError(f"OpenRouter {path}", response.status_code, str(message or ""))
    return data


def _usage(reply: Reply, data: dict[str, Any]) -> None:
    usage = data.get("usage") or {}
    reply.tokens = ints(usage)
    cost = usage.get("cost")
    reply.cost_usd = float(cost) if isinstance(cost, int | float) else None
    for name in ("server_tool_use", "server_tool_use_details"):
        searches = (usage.get(name) or {}).get("web_search_requests")
        if isinstance(searches, int):
            reply.search_count = searches


def chat(forecaster: Forecaster, setup: Setup, prompt: str, ctx: Context) -> Reply:
    body: dict[str, Any] = {
        "model": forecaster.model,
        "messages": [{"role": "user", "content": prompt}],
        "usage": {"include": True},
    }
    if setup is Setup.HOST_SEARCH:
        engine = forecaster.text("search_engine", "exa")
        body["tools"] = [{"type": "openrouter:web_search", "parameters": {"engine": engine}}]
    reply = read_chat(_post("/chat/completions", body, ctx), forecaster.model)
    reply.request = body
    return reply


def read_chat(data: dict[str, Any], model: str) -> Reply:
    reply = Reply(model_version=data.get("model") or model, raw=data)
    choice: dict[str, Any] = next(iter(data.get("choices") or []), {})
    message = choice.get("message") or {}
    content = message.get("content")
    reply.final_message = content if isinstance(content, str) else ""
    reply.reasoning_summary = bool(message.get("reasoning"))
    reply.refused = bool(message.get("refusal")) or choice.get("finish_reason") == "content_filter"
    cited: list[tuple[str, str | None]] = []
    for note in message.get("annotations") or []:
        citation = note.get("url_citation") or {}
        if note.get("type") == "url_citation" and citation.get("url"):
            cited.append((citation["url"], citation.get("title")))
            reply.page_text = reply.page_text or bool(citation.get("content"))
    reply.sources = merge_sources(cited, {url for url, _ in cited})
    _usage(reply, data)
    return reply


def decide(forecaster: Forecaster, state: str, statement: str, ctx: Context) -> Reply:
    body = {
        "model": forecaster.model,
        "state": state,
        "questions": {QUESTION_NAME: {"type": "noul", "instructions": statement}},
        "reference_date": ctx.today.isoformat(),
    }
    reply = read_decision(_post("/decisions", body, ctx), forecaster.model)
    reply.request = body
    return reply


def read_decision(data: dict[str, Any], model: str) -> Reply:
    reply = Reply(model_version=data.get("model") or model, raw=data)
    answer = (data.get("answers") or {}).get(QUESTION_NAME) or {}
    probability = answer.get("noul")
    if answer.get("type") in {"noul", "predicate"} and number(probability):
        reply.probability = float(probability)
    reply.refused = answer.get("type") == "refusal"
    _usage(reply, data)
    return reply

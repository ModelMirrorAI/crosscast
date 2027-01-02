"""GPT models on the Responses API with OpenAI's web search tool, and the Decisions API."""

from __future__ import annotations

from typing import Any

import openai as sdk

from crosscast import signin
from crosscast.lineup import Forecaster
from crosscast.models import Setup
from crosscast.runners.base import (
    CALL_TIMEOUT_SECONDS,
    Context,
    Reply,
    library,
    merge_sources,
    number,
    request_id,
)

QUESTION_NAME = "forecast"
# Without the first the response names only the pages the answer cites. The
# second adds what each search returned: a title and a snippet for each page.
SOURCES = "web_search_call.action.sources"
RESULTS = "web_search_call.results"


def chat(forecaster: Forecaster, setup: Setup, prompt: str, ctx: Context) -> Reply:
    client = signin.openai_client(ctx.env, ctx.http)
    request: dict[str, Any] = {"model": forecaster.model, "input": prompt}
    if forecaster.options.get("reasoning_summary", True):
        request["reasoning"] = {"summary": "auto"}
    if setup is Setup.NATIVE:
        request["tools"] = [{"type": "web_search"}]
        request["include"] = [SOURCES, RESULTS]
    refused = False
    try:
        response = client.responses.create(timeout=CALL_TIMEOUT_SECONDS, **request)
    except sdk.BadRequestError:
        if RESULTS not in request.get("include", []):
            raise
        # A model that does not offer the results is asked again without them,
        # so that an extra never costs the forecast.
        request["include"] = [SOURCES]
        refused = True
        response = client.responses.create(timeout=CALL_TIMEOUT_SECONDS, **request)
    reply = read_chat(response.model_dump(mode="json"), forecaster.model)
    reply.request = request
    reply.call = {
        **library("openai"),
        "request_ids": [request_id(response)],
        # True where the request with the search results was refused first.
        "results_refused": refused,
    }
    return reply


def read_chat(data: dict[str, Any], model: str) -> Reply:
    reply = Reply(model_version=data.get("model") or model, raw=data)
    listed: list[tuple[str, str | None]] = []
    cited: set[str] = set()
    text: list[str] = []
    for item in data.get("output") or []:
        kind = item.get("type")
        if kind == "web_search_call":
            reply.search_count += 1
            action = item.get("action") or {}
            for query in [action.get("query"), *(action.get("queries") or [])]:
                if isinstance(query, str) and query not in reply.queries:
                    reply.queries.append(query)
            listed.extend((s["url"], None) for s in action.get("sources") or [] if s.get("url"))
            for result in item.get("results") or []:
                if isinstance(result, dict) and isinstance(result.get("url"), str):
                    title = result.get("title")
                    listed.append((result["url"], title if isinstance(title, str) else None))
            if action.get("type") == "open_page" and action.get("url"):
                listed.append((action["url"], None))
        elif kind == "reasoning":
            reply.reasoning_summary = reply.reasoning_summary or any(
                part.get("text") for part in item.get("summary") or []
            )
        elif kind == "message":
            # Only the last message is the answer; earlier ones are commentary.
            text = []
            for part in item.get("content") or []:
                if part.get("type") == "refusal":
                    reply.refused = True
                text.append(part.get("text") or "")
                for note in part.get("annotations") or []:
                    if note.get("type") == "url_citation" and note.get("url"):
                        cited.add(note["url"])
                        listed.append((note["url"], note.get("title")))
    usage = data.get("usage") or {}
    cached = (usage.get("input_tokens_details") or {}).get("cached_tokens") or 0
    reasoning = (usage.get("output_tokens_details") or {}).get("reasoning_tokens") or 0
    reply.final_message = "".join(text)
    reply.tokens = {
        "input_tokens": usage.get("input_tokens") or 0,
        "output_tokens": usage.get("output_tokens") or 0,
        "cached_tokens": cached,
        "reasoning_tokens": reasoning,
    }
    reply.billable = {
        # Cached tokens are part of input_tokens and are charged at their own rate.
        "input": reply.tokens["input_tokens"] - cached,
        "cache_read": cached,
        "output": reply.tokens["output_tokens"],
        "search": reply.search_count,
    }
    reply.sources = merge_sources(listed, cited)
    return reply


def decide(forecaster: Forecaster, state: str, statement: str, ctx: Context) -> Reply:
    client = signin.openai_client(ctx.env, ctx.http)
    request: dict[str, Any] = {
        "model": forecaster.model,
        "input": state,
        "questions": [{"type": "predicate", "name": QUESTION_NAME, "instructions": statement}],
    }
    response = client.decisions.create(timeout=CALL_TIMEOUT_SECONDS, **request)
    reply = read_decision(response.model_dump(mode="json"), forecaster.model)
    reply.request = request
    reply.call = {**library("openai"), "request_ids": [request_id(response)]}
    return reply


def read_decision(data: dict[str, Any], model: str) -> Reply:
    reply = Reply(model_version=data.get("model") or model, raw=data)
    answer: dict[str, Any] = next(iter(data.get("answers") or []), {})
    probability = answer.get("probability")
    if answer.get("type") == "predicate" and number(probability):
        reply.probability = float(probability)
    reply.refused = answer.get("type") == "refusal"
    usage = data.get("usage") or {}
    cached = (usage.get("input_tokens_details") or {}).get("cached_tokens") or 0
    reply.tokens = {"input_tokens": usage.get("input_tokens") or 0, "cached_tokens": cached}
    reply.billable = {"input": reply.tokens["input_tokens"] - cached, "cache_read": cached}
    return reply

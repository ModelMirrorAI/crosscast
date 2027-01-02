"""Gemini models on Vertex AI with Grounding with Google Search, and Gemini Decision."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx
from google.genai import types
from google.genai.decisions import NoulQuestionParam

from crosscast import signin
from crosscast.lineup import Forecaster
from crosscast.models import Setup
from crosscast.runners.base import (
    CALL_TIMEOUT_SECONDS,
    Context,
    Reply,
    ints,
    library,
    merge_sources,
    number,
)

QUESTION_NAME = "forecast"
# Grounding names each page by a link on this host that forwards to it, and
# the link is not kept for ever, so the page's own address is read while it is.
REDIRECT_HOST = "vertexaisearch.cloud.google.com"
RESOLVE_TIMEOUT_SECONDS = 10.0
MAX_RESOLVED = 200
_BLOCKED = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"}


def chat(forecaster: Forecaster, setup: Setup, prompt: str, ctx: Context) -> Reply:
    client = signin.google_client(ctx.env)
    config: types.GenerateContentConfigDict = {
        "thinking_config": {"include_thoughts": True},
        "http_options": {"timeout": int(CALL_TIMEOUT_SECONDS * 1000)},
    }
    if setup is Setup.NATIVE:
        config["tools"] = [{"google_search": {}}]
    response = client.models.generate_content(
        model=forecaster.model, contents=prompt, config=config
    )
    data = response.model_dump(mode="json", exclude_none=True)
    resolved = resolve(_uris(data), ctx.http)
    reply = read_chat(data, forecaster.model, resolved)
    reply.request = {"model": forecaster.model, "contents": prompt, "config": dict(config)}
    reply.call = {**library("google-genai"), "resolved_links": resolved}
    return reply


def _chunks(data: dict[str, Any]) -> list[dict[str, Any]]:
    candidate: dict[str, Any] = next(iter(data.get("candidates") or []), {})
    grounding = candidate.get("grounding_metadata") or {}
    return [chunk.get("web") or {} for chunk in grounding.get("grounding_chunks") or []]


def _uris(data: dict[str, Any]) -> list[str]:
    return [page["uri"] for page in _chunks(data) if isinstance(page.get("uri"), str)]


def resolve(uris: list[str], http: httpx.Client) -> dict[str, str]:
    """The address each forwarding link leads to, for the links that say.

    Only Google's own forwarding host is asked, and the page it names is never
    opened: the address is read from the answer and nothing is followed. A link
    that does not answer with one is left as it is.
    """
    resolved: dict[str, str] = {}
    for uri in list(dict.fromkeys(uris))[:MAX_RESOLVED]:
        parts = urlsplit(uri)
        if parts.scheme != "https" or parts.hostname != REDIRECT_HOST:
            continue
        try:
            answer = http.head(uri, follow_redirects=False, timeout=RESOLVE_TIMEOUT_SECONDS)
            if answer.status_code == 405:
                # A host that answers only a full request is asked for one.
                answer = http.get(uri, follow_redirects=False, timeout=RESOLVE_TIMEOUT_SECONDS)
        except (httpx.HTTPError, httpx.InvalidURL):
            # A link that cannot be reached, or that names no address a client can read.
            continue
        target = answer.headers.get("location", "")
        if answer.is_redirect and urlsplit(target).scheme in {"http", "https"}:
            resolved[uri] = target
    return resolved


def read_chat(data: dict[str, Any], model: str, resolved: dict[str, str] | None = None) -> Reply:
    reply = Reply(model_version=data.get("model_version") or model, raw=data)
    candidate: dict[str, Any] = next(iter(data.get("candidates") or []), {})
    parts = (candidate.get("content") or {}).get("parts") or []
    reply.final_message = "".join(
        part["text"] for part in parts if part.get("text") and not part.get("thought")
    )
    reply.reasoning_summary = any(part.get("thought") and part.get("text") for part in parts)
    blocked = (data.get("prompt_feedback") or {}).get("block_reason")
    reply.refused = bool(blocked) or candidate.get("finish_reason") in _BLOCKED

    grounding = candidate.get("grounding_metadata") or {}
    reply.queries = [q for q in grounding.get("web_search_queries") or [] if isinstance(q, str)]
    # A page is named by its own address where its forwarding link gave one.
    pages = [
        page | {"uri": (resolved or {}).get(page["uri"], page["uri"])} if page.get("uri") else page
        for page in _chunks(data)
    ]
    cited_indices = {
        index
        for support in grounding.get("grounding_supports") or []
        for index in support.get("grounding_chunk_indices") or []
    }
    cited = {
        pages[index]["uri"]
        for index in cited_indices
        if index < len(pages) and pages[index].get("uri")
    }
    reply.sources = merge_sources(
        [(page["uri"], page.get("title")) for page in pages if page.get("uri")], cited
    )

    reply.tokens = ints(data.get("usage_metadata"))
    cached = reply.tokens.get("cached_content_token_count", 0)
    prompt_tokens = reply.tokens.get("prompt_token_count", 0)
    # Each query the model ran is one billed grounding query.
    reply.search_count = len(reply.queries)
    reply.billable = {
        "input": prompt_tokens + reply.tokens.get("tool_use_prompt_token_count", 0) - cached,
        "cache_read": cached,
        # Thinking is billed as output.
        "output": reply.tokens.get("candidates_token_count", 0)
        + reply.tokens.get("thoughts_token_count", 0),
        "search": reply.search_count,
    }
    return reply


def decide(forecaster: Forecaster, state: str, statement: str, ctx: Context) -> Reply:
    client = signin.google_client(ctx.env)
    questions = {QUESTION_NAME: NoulQuestionParam(type="noul", instructions=statement)}
    response = client.decisions.create(
        model=forecaster.model, input=state, questions=questions, timeout=CALL_TIMEOUT_SECONDS
    )
    reply = read_decision(response.model_dump(mode="json", exclude_none=True), forecaster.model)
    reply.request = {"model": forecaster.model, "input": state, "questions": dict(questions)}
    reply.call = library("google-genai")
    return reply


def read_decision(data: dict[str, Any], model: str) -> Reply:
    # The response names no model, so the one asked for stands as the version.
    reply = Reply(model_version=model, raw=data)
    answer = (data.get("answers") or {}).get(QUESTION_NAME) or {}
    probability = answer.get("noul")
    if answer.get("type") == "noul" and number(probability):
        reply.probability = float(probability)
    reply.refused = bool((data.get("prompt_feedback") or {}).get("block_reason"))
    reply.tokens = ints(data.get("usage"))
    reply.billable = {"input": reply.tokens.get("total_input_tokens", 0)}
    return reply

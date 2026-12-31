"""Gemini models on Vertex AI with Grounding with Google Search, and Gemini Decision."""

from __future__ import annotations

from typing import Any

from google.genai import types
from google.genai.decisions import NoulQuestionParam

from crosscast import signin
from crosscast.lineup import Forecaster
from crosscast.models import Setup
from crosscast.runners.base import CALL_TIMEOUT_SECONDS, Context, Reply, ints, merge_sources, number

QUESTION_NAME = "forecast"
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
    return read_chat(response.model_dump(mode="json", exclude_none=True), forecaster.model)


def read_chat(data: dict[str, Any], model: str) -> Reply:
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
    pages = [chunk.get("web") or {} for chunk in grounding.get("grounding_chunks") or []]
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
    response = client.decisions.create(
        model=forecaster.model,
        input=state,
        questions={QUESTION_NAME: NoulQuestionParam(type="noul", instructions=statement)},
        timeout=CALL_TIMEOUT_SECONDS,
    )
    return read_decision(response.model_dump(mode="json", exclude_none=True), forecaster.model)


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

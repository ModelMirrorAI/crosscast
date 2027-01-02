"""Claude models on the Messages API, with Anthropic's own search and fetch tools."""

from __future__ import annotations

from collections import Counter
from typing import Any

from crosscast import signin
from crosscast.lineup import Forecaster
from crosscast.models import Setup
from crosscast.runners.base import Context, Reply, library, merge_sources

MAX_TOKENS = 32_000
# The server pauses a long tool loop and expects the turn to be sent back.
MAX_CONTINUATIONS = 8
NATIVE_TOOLS: list[dict[str, str]] = [
    {"type": "web_search_20260318", "name": "web_search"},
    {"type": "web_fetch_20260318", "name": "web_fetch"},
]
_USAGE = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
_TOOL_USAGE = ("web_search_requests", "web_fetch_requests")


def chat(forecaster: Forecaster, setup: Setup, prompt: str, ctx: Context) -> Reply:
    client = signin.anthropic_client(ctx.env, ctx.http)
    request: dict[str, Any] = {"model": forecaster.model, "max_tokens": MAX_TOKENS}
    if forecaster.text("thinking", "adaptive") == "adaptive":
        request["thinking"] = {"type": "adaptive", "display": "summarized"}
    if setup is Setup.NATIVE:
        request["tools"] = NATIVE_TOOLS
    messages: list[Any] = [{"role": "user", "content": prompt}]
    turns: list[dict[str, Any]] = []
    request_ids: list[str | None] = []
    for _ in range(MAX_CONTINUATIONS):
        # Streamed, because the API refuses a long request made any other way.
        with client.messages.stream(messages=messages, **request) as stream:
            message = stream.get_final_message()
            # The final message is built from the stream's events and carries
            # no id of its own; the stream holds the one its response came with.
            sent = getattr(stream, "request_id", None)
        turns.append(message.model_dump(mode="json"))
        request_ids.append(sent if isinstance(sent, str) else None)
        if message.stop_reason != "pause_turn":
            break
        # The paused turn goes back exactly as the SDK received it.
        messages = [*messages, {"role": "assistant", "content": message.content}]
    reply = read(turns, forecaster.model)
    # A paused turn is sent back as received, so the first request and the
    # turns together are every request that was made.
    reply.request = {**request, "messages": [{"role": "user", "content": prompt}]}
    reply.call = {**library("anthropic"), "request_ids": request_ids}
    return reply


def _name(value: Any) -> str:
    """A provider's name for a kind of part, and never anything longer."""
    return value[:64] if isinstance(value, str) else type(value).__name__


def read(turns: list[dict[str, Any]], model: str) -> Reply:
    """Build the reply from the turns of one request, in order."""
    tokens: dict[str, int] = {}
    for turn in turns:
        usage = turn.get("usage") or {}
        tool_usage = usage.get("server_tool_use") or {}
        for name in _USAGE:
            tokens[name] = tokens.get(name, 0) + (usage.get(name) or 0)
        for name in _TOOL_USAGE:
            tokens[name] = tokens.get(name, 0) + (tool_usage.get(name) or 0)

    queries: list[str] = []
    listed: list[tuple[str, str | None]] = []
    cited: set[str] = set()
    closing: list[str] = []
    shape: Counter[str] = Counter()
    reply = Reply(model_version=turns[-1].get("model") or model, raw=turns)
    for block in (block for turn in turns for block in turn.get("content") or []):
        kind = block.get("type")
        shape[f"block:{_name(kind)}"] += 1
        nested = block.get("content")
        for item in nested if isinstance(nested, list) else [nested]:
            if isinstance(item, dict):
                shape[f"in:{_name(kind)}:{_name(item.get('type'))}"] += 1
                if "error_code" in item:
                    shape[f"error:{_name(kind)}:{_name(item['error_code'])}"] += 1
        if kind == "text":
            closing.append(block.get("text") or "")
            for citation in block.get("citations") or []:
                shape[f"citation:{_name(citation.get('type'))}"] += 1
                if citation.get("url"):
                    cited.add(citation["url"])
                    listed.append((citation["url"], citation.get("title")))
            continue
        if kind in {"thinking", "redacted_thinking"}:
            reply.reasoning_summary = reply.reasoning_summary or bool(block.get("thinking"))
            continue
        # Anything else is a tool step, so the text before it was not the answer.
        closing = []
        content = block.get("content")
        if kind == "server_tool_use" and block.get("name") == "web_search":
            query = (block.get("input") or {}).get("query")
            if isinstance(query, str):
                queries.append(query)
        elif kind == "web_search_tool_result" and isinstance(content, list):
            listed.extend((item["url"], item.get("title")) for item in content if item.get("url"))
        elif kind == "web_fetch_tool_result" and isinstance(content, dict) and content.get("url"):
            listed.append((content["url"], (content.get("content") or {}).get("title")))
            reply.page_text = True

    reply.final_message = "".join(closing)
    reply.refused = turns[-1].get("stop_reason") == "refusal"
    reply.tokens = tokens
    reply.search_count = tokens["web_search_requests"]
    reply.billable = {
        "input": tokens["input_tokens"],
        "output": tokens["output_tokens"],
        "cache_read": tokens["cache_read_input_tokens"],
        "cache_write": tokens["cache_creation_input_tokens"],
        "search": tokens["web_search_requests"],
    }
    reply.queries = queries
    reply.shape = dict(shape)
    reply.sources = merge_sources(listed, cited)
    # Claude's current search tool passes results through code execution and
    # attaches no citation to what it then writes, so none is the usual case.
    reply.marks_citations = bool(cited)
    return reply

"""One forecast as an ordered list of steps, the same for every provider.

Each provider reports what a model did in its own shape. A transcript puts
those shapes into one: what was asked, then each thing the model thought,
searched for, opened and wrote, then its answer. It is built from the stored
request and response alone, so it can be built again from them at any time
and adds nothing a provider did not report.

A transcript is an aid to reading. The stored response stays the record. A
part of a model's turn that this module does not read (a kind of block, item,
action, part or message field it has no step for) is kept as a step of kind
``other`` that names it, so a reader can see that something was there. Usage,
ids and the other fields around the turn are not steps and stay in the
response.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from crosscast.lineup import Kind, Provider

StepKind = Literal[
    "prompt",  # what the forecaster was asked
    "thinking",  # the provider's summary of the model's reasoning
    "message",  # prose written before the answer
    "search",  # queries sent to a search tool
    "results",  # pages a search listed
    "open",  # a page opened or fetched
    "find",  # a search for text within a page
    "page",  # a page's content arriving
    "code",  # code the model ran
    "output",  # what that code returned
    "answer",  # the closing message, or the probability a decision model gave
    "other",  # a part this module does not read, named in ``note``
]


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: StepKind
    text: str | None = None
    queries: list[str] = Field(default_factory=list)
    urls: list[str] = Field(default_factory=list)
    # What the step leaves out or cannot show, in a few words.
    note: str | None = None


class Transcript(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # False where the response does not say when a search happened relative
    # to what the model wrote, so its searches are listed ahead of its prose.
    ordered: bool
    steps: list[Step]


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _urls(items: Any, key: str = "url") -> list[str]:
    return [item[key] for item in _dicts(items) if isinstance(item.get(key), str)]


def _written(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)


def _close(steps: list[Step]) -> list[Step]:
    """Mark the prose after the last tool step as the answer."""
    closed = list(steps)
    for index in range(len(closed) - 1, -1, -1):
        if closed[index].kind == "thinking":
            continue
        if closed[index].kind != "message":
            break
        closed[index] = closed[index].model_copy(update={"kind": "answer"})
    return closed


def _anthropic(request: dict[str, Any], response: Any) -> Transcript:
    steps: list[Step] = []
    first = next(iter(_dicts(request.get("messages"))), {})
    if _text(first.get("content")):
        steps.append(Step(kind="prompt", text=first["content"]))
    for block in (block for turn in _dicts(response) for block in _dicts(turn.get("content"))):
        kind = block.get("type")
        content = block.get("content")
        if kind == "thinking":
            summary = _text(block.get("thinking"))
            steps.append(Step(kind="thinking", text=summary, note=None if summary else "withheld"))
        elif kind == "redacted_thinking":
            steps.append(Step(kind="thinking", note="withheld"))
        elif kind == "text":
            steps.append(Step(kind="message", text=block.get("text") or ""))
        elif kind == "server_tool_use":
            tool, sent = block.get("name"), block.get("input")
            sent = _dict(sent)
            if tool == "web_search" and _text(sent.get("query")):
                steps.append(Step(kind="search", queries=[sent["query"]]))
            elif tool == "web_fetch" and _text(sent.get("url")):
                steps.append(Step(kind="open", urls=[sent["url"]]))
            elif tool in {"web_search", "web_fetch"}:
                steps.append(Step(kind="other", text=_written(sent), note=f"{tool} input"))
            else:
                code = _text(sent.get("code")) or _text(sent.get("command")) or _written(sent)
                steps.append(Step(kind="code", text=code, note=_text(tool)))
        elif kind == "web_search_tool_result":
            if isinstance(content, list):
                steps.append(Step(kind="results", urls=_urls(content)))
            else:
                failure = _dict(content).get("error_code")
                steps.append(Step(kind="results", note=f"failed: {failure}"))
        elif kind == "web_fetch_tool_result":
            page = _dict(content)
            if _text(page.get("url")):
                steps.append(Step(kind="page", urls=[page["url"]]))
            else:
                steps.append(Step(kind="page", note=f"failed: {page.get('error_code')}"))
        elif isinstance(kind, str) and kind.endswith("code_execution_tool_result"):
            result = _dict(content)
            stdout = _text(result.get("stdout"))
            if result.get("error_code") is not None:
                note: str | None = f"failed: {result['error_code']}"
            elif _text(result.get("stderr")) or result.get("return_code"):
                note = f"return code {result.get('return_code')}: {result.get('stderr') or ''}"
            elif stdout is None and "stdout" not in result:
                # The provider returns these results encrypted.
                note = "not readable"
            else:
                note = None
            steps.append(Step(kind="output", text=stdout, note=note))
        else:
            steps.append(Step(kind="other", note=_written(kind)[:64]))
    return Transcript(ordered=True, steps=_close(steps))


def _openai(request: dict[str, Any], response: Any) -> Transcript:
    data = _dict(response)
    steps: list[Step] = []
    if _text(request.get("input")):
        steps.append(Step(kind="prompt", text=request["input"]))
    for item in _dicts(data.get("output")):
        kind = item.get("type")
        if kind == "reasoning":
            summary = "\n\n".join(
                part["text"] for part in _dicts(item.get("summary")) if _text(part.get("text"))
            )
            steps.append(
                Step(kind="thinking", text=summary or None, note=None if summary else "withheld")
            )
        elif kind == "web_search_call":
            action = _dict(item.get("action"))
            act = action.get("type")
            if act == "open_page":
                steps.append(Step(kind="open", urls=[u for u in [_text(action.get("url"))] if u]))
            elif act == "find_in_page":
                steps.append(
                    Step(
                        kind="find",
                        text=_text(action.get("pattern")),
                        urls=[u for u in [_text(action.get("url"))] if u],
                    )
                )
            elif act != "search":
                steps.append(Step(kind="other", note=f"web_search_call: {_written(act)}"[:64]))
            else:
                queries = [action.get("query"), *(action.get("queries") or [])]
                unique = list(dict.fromkeys(q for q in queries if isinstance(q, str) and q))
                steps.append(Step(kind="search", queries=unique))
                listed = [*_urls(item.get("results")), *_urls(action.get("sources"))]
                if listed:
                    steps.append(Step(kind="results", urls=list(dict.fromkeys(listed))))
        elif kind == "message":
            text = "".join(_text(part.get("text")) or "" for part in _dicts(item.get("content")))
            refusal = "".join(
                _text(part.get("refusal")) or "" for part in _dicts(item.get("content"))
            )
            steps.append(
                Step(kind="message", text=text, note=f"refusal: {refusal}" if refusal else None)
            )
        else:
            steps.append(Step(kind="other", note=_written(kind)[:64]))
    # Only the last message is the answer; earlier ones are commentary.
    for index in range(len(steps) - 1, -1, -1):
        if steps[index].kind == "message":
            steps[index] = steps[index].model_copy(update={"kind": "answer"})
            break
    return Transcript(ordered=True, steps=steps)


def _google(request: dict[str, Any], call: dict[str, Any], response: Any) -> Transcript:
    data = _dict(response)
    steps: list[Step] = []
    if _text(request.get("contents")):
        steps.append(Step(kind="prompt", text=request["contents"]))
    candidate = next(iter(_dicts(data.get("candidates"))), {})
    grounding = candidate.get("grounding_metadata")
    grounding = _dict(grounding)
    queries = [q for q in grounding.get("web_search_queries") or [] if isinstance(q, str)]
    if queries:
        steps.append(Step(kind="search", queries=queries))
    resolved = call.get("resolved_links")
    resolved = _dict(resolved)
    pages = [chunk.get("web") for chunk in _dicts(grounding.get("grounding_chunks"))]
    listed = [resolved.get(uri, uri) for uri in _urls(pages, "uri")]
    if listed:
        steps.append(Step(kind="results", urls=list(dict.fromkeys(listed))))
    for part in _dicts(_dict(candidate.get("content")).get("parts")):
        if _text(part.get("text")):
            steps.append(
                Step(kind="thinking" if part.get("thought") else "answer", text=part["text"])
            )
        else:
            # A part with no prose is named by the fields it holds.
            steps.append(Step(kind="other", note=", ".join(sorted(map(str, part)))[:64]))
    blocked = _dict(data.get("prompt_feedback")).get("block_reason")
    if blocked:
        steps.append(Step(kind="other", note=f"blocked: {_written(blocked)}"[:64]))
    return Transcript(ordered=False, steps=steps)


def _openrouter(request: dict[str, Any], response: Any) -> Transcript:
    data = _dict(response)
    steps: list[Step] = []
    first = next(iter(_dicts(request.get("messages"))), {})
    if _text(first.get("content")):
        steps.append(Step(kind="prompt", text=first["content"]))
    choice = next(iter(_dicts(data.get("choices"))), {})
    message = _dict(choice.get("message"))
    cited = [
        note.get("url_citation")
        for note in _dicts(message.get("annotations"))
        if note.get("type") == "url_citation"
    ]
    if _urls(cited):
        steps.append(Step(kind="results", urls=list(dict.fromkeys(_urls(cited)))))
    if _text(message.get("reasoning")):
        steps.append(Step(kind="thinking", text=message["reasoning"]))
    if _text(message.get("content")):
        steps.append(Step(kind="answer", text=message["content"]))
    if _text(message.get("refusal")):
        steps.append(Step(kind="other", text=message["refusal"], note="refusal"))
    # What else the message holds is named, since nothing here reads it.
    read = {"role", "content", "reasoning", "annotations", "refusal"}
    if message.get("content") is not None and not isinstance(message["content"], str):
        read = read - {"content"}
    for name in sorted(set(map(str, message)) - read):
        if message[name] not in (None, [], "", {}):
            steps.append(Step(kind="other", note=name[:64]))
    return Transcript(ordered=False, steps=steps)


def _decision(request: dict[str, Any], response: Any) -> Transcript:
    """A decision model is given a state and a statement and returns a number."""
    data = _dict(response)
    steps: list[Step] = []
    state = _text(request.get("input")) or _text(request.get("state"))
    if state:
        steps.append(Step(kind="prompt", text=state))
    questions = request.get("questions")
    asked = list(questions.values()) if isinstance(questions, dict) else questions
    for question in _dicts(asked):
        if _text(question.get("instructions")):
            steps.append(Step(kind="prompt", text=question["instructions"], note="statement"))
    answers = data.get("answers")
    given = list(answers.values()) if isinstance(answers, dict) else answers
    for answer in _dicts(given):
        steps.append(Step(kind="answer", text=_written(answer)))
    return Transcript(ordered=True, steps=steps)


def _service(request: dict[str, Any], response: Any) -> Transcript:
    data = _dict(response)
    steps = [Step(kind="prompt", text=_written(row)) for row in _dicts(request.get("input"))]
    result = _dict(data.get("result"))
    for row in _dicts(result.get("data")):
        rationale = _text(row.get("rationale"))
        steps.append(
            Step(kind="answer", text=rationale, note=f"probability: {row.get('probability')}")
        )
    return Transcript(ordered=True, steps=steps)


def build(provider: Provider, kind: Kind, stored: dict[str, Any]) -> Transcript:
    """The transcript of one stored call: its ``request``, ``call`` and ``response``."""
    request = _dict(stored.get("request"))
    call = _dict(stored.get("call"))
    response = stored.get("response")
    if kind is Kind.SERVICE:
        return _service(request, response)
    if kind is Kind.DECISION:
        return _decision(request, response)
    if provider is Provider.ANTHROPIC:
        return _anthropic(request, response)
    if provider is Provider.OPENAI:
        return _openai(request, response)
    if provider is Provider.GOOGLE:
        return _google(request, call, response)
    if provider is Provider.OPENROUTER:
        return _openrouter(request, response)
    return Transcript(ordered=True, steps=[])

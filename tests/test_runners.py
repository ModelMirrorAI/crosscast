from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace
from typing import Any

import httpx
import httpx2
import openai as openai_sdk
import pytest

from crosscast import signin
from crosscast.lineup import Forecaster
from crosscast.models import Setup
from crosscast.runners import anthropic, futuresearch, google, openai, openrouter
from crosscast.runners.base import CallError, CapReached, Context, SpendCap, merge_sources
from tests.conftest import make_question

SECRET = "s3cret-value"
ENV = {
    "ACTIONS_ID_TOKEN_REQUEST_URL": "https://oidc.example/token?api-version=1",
    "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "runner-" + SECRET,
    "OPENROUTER_FEDERATION_POLICY_ID": "policy",
    "OPENROUTER_WIF_AUDIENCE": "https://openrouter.ai/api/v1",
    "FUTURESEARCH_API_KEY": "fs-" + SECRET,
}


def forecaster(provider: str, kind: str = "chat", **changes: Any) -> Forecaster:
    setups = {"chat": ["native"], "decision": ["tools-off"], "service": ["service"]}[kind]
    if provider == "openrouter" and kind == "chat":
        setups = ["tools-off", "host-search"]
    base = {"id": "example", "provider": provider, "kind": kind, "model": "m-1", "setups": setups}
    return Forecaster.model_validate(base | changes)


def context(http: httpx.Client | None = None, cap: SpendCap | None = None) -> Context:
    ticks = iter(range(0, 10_000_000, 10))
    return Context(
        env=ENV,
        http=http or httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
        today=date(2026, 12, 31),
        cap=cap,
        sleep=lambda seconds: None,
        clock=lambda: float(next(ticks)),
    )


class Dumped:
    """Stands in for an SDK response object."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self.stop_reason = data.get("stop_reason")
        self.content = data.get("content")

    def model_dump(self, **kwargs: Any) -> dict[str, Any]:
        return self.data


# --- Anthropic ----------------------------------------------------------------

SEARCH_TURN = {
    "model": "claude-example-20261201",
    "stop_reason": "pause_turn",
    "content": [
        {"type": "thinking", "thinking": "Plan the search."},
        {"type": "text", "text": "Let me look."},
        {"type": "server_tool_use", "name": "web_search", "input": {"query": "rate decision"}},
        {
            "type": "web_search_tool_result",
            "content": [
                {"type": "web_search_result", "url": "https://a.example/1", "title": "One"},
                {"type": "web_search_result", "url": "https://a.example/2", "title": "Two"},
            ],
        },
    ],
    "usage": {
        "input_tokens": 1000,
        "output_tokens": 200,
        "cache_read_input_tokens": 50,
        "cache_creation_input_tokens": None,
        "server_tool_use": {"web_search_requests": 1, "web_fetch_requests": 0},
    },
}
ANSWER_TURN = {
    "model": "claude-example-20261201",
    "stop_reason": "end_turn",
    "content": [
        {"type": "server_tool_use", "name": "web_fetch", "input": {"url": "https://a.example/3"}},
        {
            "type": "web_fetch_tool_result",
            "content": {"type": "web_fetch_result", "url": "https://a.example/3", "content": {}},
        },
        {
            "type": "text",
            "text": "Based on the release, ",
            "citations": [
                {"type": "web_search_result_location", "url": "https://a.example/1", "title": "One"}
            ],
        },
        {"type": "text", "text": '{"probability": 0.4}'},
    ],
    "usage": {
        "input_tokens": 3000,
        "output_tokens": 500,
        "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 10,
        "server_tool_use": {"web_search_requests": 0, "web_fetch_requests": 1},
    },
}


def test_anthropic_reads_searches_fetches_citations_and_summed_usage() -> None:
    reply = anthropic.read([SEARCH_TURN, ANSWER_TURN], "claude-example")
    assert reply.model_version == "claude-example-20261201"
    # Text written before a tool step is not part of the answer.
    assert reply.final_message == 'Based on the release, {"probability": 0.4}'
    assert reply.queries == ["rate decision"]
    assert [(s.url, s.cited) for s in reply.sources] == [
        ("https://a.example/1", True),
        ("https://a.example/2", False),
        ("https://a.example/3", False),
    ]
    assert reply.page_text and reply.reasoning_summary and not reply.refused
    assert reply.search_count == 1
    assert reply.billable == {
        "input": 4000,
        "output": 700,
        "cache_read": 50,
        "cache_write": 10,
        "search": 1,
    }
    assert reply.tokens["web_fetch_requests"] == 1
    assert reply.marks_citations
    unmarked = ANSWER_TURN | {"content": [{"type": "text", "text": "no marks"}]}
    assert not anthropic.read([SEARCH_TURN, unmarked], "m").marks_citations
    # The kinds of part are counted by name, so an unread field shows up.
    assert reply.shape["block:text"] >= 1
    assert not any(len(key) > 200 for key in reply.shape)
    parts: list[dict[str, Any]] = [
        {"type": "text", "text": "x"},
        {"type": "r", "content": "page text"},
        {"type": "web_search_tool_result", "content": {"type": "e", "error_code": "too_long"}},
    ]
    odd = {"content": parts}
    assert anthropic.read([ANSWER_TURN | odd], "m").shape == {
        "block:text": 1,
        "block:r": 1,
        "block:web_search_tool_result": 1,
        "in:web_search_tool_result:e": 1,
        "error:web_search_tool_result:too_long": 1,
    }
    assert reply.shape["citation:web_search_result_location"] == 1
    assert reply.shape["in:web_search_tool_result:web_search_result"] == 2
    assert all(isinstance(count, int) for count in reply.shape.values())


def test_anthropic_marks_a_refusal() -> None:
    turn = ANSWER_TURN | {"stop_reason": "refusal", "content": []}
    assert anthropic.read([turn], "m").refused


def test_anthropic_sends_a_paused_turn_back_and_asks_for_the_native_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[dict[str, Any]] = []
    turns = iter([SEARCH_TURN, ANSWER_TURN])

    @contextmanager
    def stream(**request: Any) -> Any:
        requests.append(request)
        yield SimpleNamespace(
            get_final_message=lambda: Dumped(next(turns)), request_id=f"req-{len(requests)}"
        )

    client = SimpleNamespace(messages=SimpleNamespace(stream=stream))
    monkeypatch.setattr(signin, "anthropic_client", lambda env, http: client)
    reply = anthropic.chat(forecaster("anthropic"), Setup.NATIVE, "the prompt", context())

    assert len(requests) == 2
    assert requests[0]["messages"] == [{"role": "user", "content": "the prompt"}]
    assert requests[1]["messages"][1] == {"role": "assistant", "content": SEARCH_TURN["content"]}
    assert [tool["name"] for tool in requests[0]["tools"]] == ["web_search", "web_fetch"]
    assert requests[0]["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert reply.raw == [SEARCH_TURN, ANSWER_TURN]
    # The request is kept as it was first sent, with one id for each turn.
    assert reply.request["messages"] == [{"role": "user", "content": "the prompt"}]
    assert reply.request["tools"] == requests[0]["tools"]
    assert reply.call["library"] == "anthropic"
    assert reply.call["request_ids"] == ["req-1", "req-2"]


# --- OpenAI -------------------------------------------------------------------

RESPONSE = {
    "model": "gpt-example-2026-12-01",
    "output": [
        {"type": "reasoning", "summary": [{"type": "summary_text", "text": "Thought."}]},
        {
            "type": "web_search_call",
            "action": {
                "type": "search",
                "query": "rate decision",
                "queries": ["rate decision", "central bank calendar"],
                "sources": [{"type": "url", "url": "https://b.example/1"}],
            },
        },
        {"type": "web_search_call", "action": {"type": "open_page", "url": "https://b.example/2"}},
        {"type": "message", "content": [{"type": "output_text", "text": "Checking."}]},
        {
            "type": "message",
            "content": [
                {
                    "type": "output_text",
                    "text": '{"probability": 0.6}',
                    "annotations": [
                        {"type": "url_citation", "url": "https://b.example/1", "title": "B1"}
                    ],
                }
            ],
        },
    ],
    "usage": {
        "input_tokens": 5000,
        "output_tokens": 900,
        "input_tokens_details": {"cached_tokens": 1000},
        "output_tokens_details": {"reasoning_tokens": 400},
    },
}


def test_openai_reads_calls_sources_and_the_last_message() -> None:
    reply = openai.read_chat(RESPONSE, "gpt-example")
    assert reply.model_version == "gpt-example-2026-12-01"
    assert reply.final_message == '{"probability": 0.6}'
    assert reply.queries == ["rate decision", "central bank calendar"]
    assert [(s.url, s.title, s.cited) for s in reply.sources] == [
        ("https://b.example/1", "B1", True),
        ("https://b.example/2", None, False),
    ]
    assert reply.search_count == 2
    assert reply.reasoning_summary and not reply.page_text
    # Cached tokens are counted inside input_tokens, so they are split out.
    assert reply.billable == {"input": 4000, "cache_read": 1000, "output": 900, "search": 2}


def test_openai_asks_for_search_and_the_full_source_list(monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[dict[str, Any]] = []

    def create(**request: Any) -> Dumped:
        requests.append(request)
        return Dumped(RESPONSE)

    client = SimpleNamespace(responses=SimpleNamespace(create=create))
    monkeypatch.setattr(signin, "openai_client", lambda env, http: client)
    openai.chat(forecaster("openai"), Setup.NATIVE, "the prompt", context())
    openai.chat(forecaster("openai"), Setup.TOOLS_OFF, "the prompt", context())
    assert requests[0]["tools"] == [{"type": "web_search"}]
    assert requests[0]["include"] == ["web_search_call.action.sources", "web_search_call.results"]
    assert "tools" not in requests[1]


def test_openai_records_the_request_and_its_id(monkeypatch: pytest.MonkeyPatch) -> None:
    response = Dumped(RESPONSE)
    response._request_id = "req-7"  # type: ignore[attr-defined]
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **request: response))
    monkeypatch.setattr(signin, "openai_client", lambda env, http: client)
    reply = openai.chat(forecaster("openai"), Setup.NATIVE, "the prompt", context())
    assert reply.request["input"] == "the prompt"
    assert reply.request["reasoning"] == {"summary": "auto"}
    assert reply.call["request_ids"] == ["req-7"]
    assert reply.call["library"] == "openai"


def test_openai_asks_again_without_the_results_a_model_does_not_offer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    includes: list[list[str]] = []

    def create(**request: Any) -> Dumped:
        includes.append(list(request.get("include", [])))
        if "web_search_call.results" in request.get("include", []):
            refused = httpx2.Response(400, request=httpx2.Request("POST", "https://api.example"))
            raise openai_sdk.BadRequestError("unknown include", response=refused, body=None)
        return Dumped(RESPONSE)

    client = SimpleNamespace(responses=SimpleNamespace(create=create))
    monkeypatch.setattr(signin, "openai_client", lambda env, http: client)
    reply = openai.chat(forecaster("openai"), Setup.NATIVE, "the prompt", context())
    assert includes == [
        ["web_search_call.action.sources", "web_search_call.results"],
        ["web_search_call.action.sources"],
    ]
    # The record shows the request that was answered, and that one was refused.
    assert reply.request["include"] == ["web_search_call.action.sources"]
    assert reply.call["results_refused"] is True
    assert reply.final_message == '{"probability": 0.6}'


def test_openai_without_search_does_not_ask_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    def create(**request: Any) -> Dumped:
        calls.append(request)
        refused = httpx2.Response(400, request=httpx2.Request("POST", "https://api.example"))
        raise openai_sdk.BadRequestError("no such model", response=refused, body=None)

    client = SimpleNamespace(responses=SimpleNamespace(create=create))
    monkeypatch.setattr(signin, "openai_client", lambda env, http: client)
    with pytest.raises(openai_sdk.BadRequestError):
        openai.chat(forecaster("openai"), Setup.TOOLS_OFF, "the prompt", context())
    assert len(calls) == 1


def test_openai_reads_the_title_of_each_search_result() -> None:
    searched = {
        "type": "web_search_call",
        "action": {"type": "search", "query": "q"},
        "results": [
            {"type": "text_result", "url": "https://b.example/2", "title": "B2", "snippet": "..."},
            {"type": "text_result", "url": "https://b.example/3", "title": "B3", "snippet": "..."},
            # Parts a reader cannot use are passed over and never fail the reply.
            {"type": "image_result", "caption": "a chart"},
            {"type": "text_result", "url": "https://b.example/3", "title": 7},
            "not a result",
        ],
    }
    reply = openai.read_chat(RESPONSE | {"output": [*RESPONSE["output"], searched]}, "m")
    assert [(s.url, s.title, s.cited) for s in reply.sources] == [
        ("https://b.example/1", "B1", True),
        ("https://b.example/2", "B2", False),
        ("https://b.example/3", "B3", False),
    ]


def test_openai_decision_returns_the_predicate_probability(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[dict[str, Any]] = []
    data = {
        "model": "gpt-6-luna",
        "answers": [{"type": "predicate", "name": "forecast", "probability": 0.25}],
        "usage": {"input_tokens": 300, "input_tokens_details": {"cached_tokens": 0}},
    }

    def create(**request: Any) -> Dumped:
        requests.append(request)
        return Dumped(data)

    client = SimpleNamespace(decisions=SimpleNamespace(create=create))
    monkeypatch.setattr(signin, "openai_client", lambda env, http: client)
    reply = openai.decide(forecaster("openai", "decision"), "the state", "It is yes.", context())
    assert requests[0]["input"] == "the state"
    assert requests[0]["questions"] == [
        {"type": "predicate", "name": "forecast", "instructions": "It is yes."}
    ]
    assert reply.probability == 0.25
    assert reply.billable == {"input": 300, "cache_read": 0}


def test_openai_decision_refusal_carries_no_probability() -> None:
    reply = openai.read_decision({"answers": [{"type": "refusal", "name": "forecast"}]}, "m")
    assert reply.refused and reply.probability is None


# --- Google -------------------------------------------------------------------

GENERATED = {
    "model_version": "gemini-example-001",
    "candidates": [
        {
            "finish_reason": "STOP",
            "content": {
                "parts": [
                    {"text": "Weighing it.", "thought": True},
                    {"text": 'Answer: {"probability": 0.7}'},
                ]
            },
            "grounding_metadata": {
                "web_search_queries": ["q one", "q two"],
                "grounding_chunks": [
                    {"web": {"uri": "https://c.example/1", "title": "C1"}},
                    {"web": {"uri": "https://c.example/2", "title": "C2"}},
                ],
                "grounding_supports": [{"grounding_chunk_indices": [1, 9]}],
            },
        }
    ],
    "usage_metadata": {
        "prompt_token_count": 2000,
        "candidates_token_count": 300,
        "thoughts_token_count": 700,
        "tool_use_prompt_token_count": 4000,
        "total_token_count": 7000,
    },
}


def test_google_reads_grounding_thoughts_and_usage() -> None:
    reply = google.read_chat(GENERATED, "gemini-example")
    assert reply.model_version == "gemini-example-001"
    assert reply.final_message == 'Answer: {"probability": 0.7}'
    assert reply.queries == ["q one", "q two"]
    assert [(s.url, s.cited) for s in reply.sources] == [
        ("https://c.example/1", False),
        ("https://c.example/2", True),
    ]
    assert reply.reasoning_summary and not reply.refused
    assert reply.search_count == 2
    # Thinking is billed as output; tool-use prompt tokens as input.
    assert reply.billable == {"input": 6000, "cache_read": 0, "output": 1000, "search": 2}


def test_google_marks_a_blocked_prompt_as_refused() -> None:
    assert google.read_chat({"prompt_feedback": {"block_reason": "SAFETY"}}, "m").refused
    assert google.read_chat({"candidates": [{"finish_reason": "SAFETY"}]}, "m").refused


def test_google_calls_vertex_with_search_grounding(monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[dict[str, Any]] = []

    def generate_content(**request: Any) -> Dumped:
        requests.append(request)
        return Dumped(GENERATED)

    def create(**request: Any) -> Dumped:
        requests.append(request)
        return Dumped(
            {
                "answers": {"forecast": {"type": "noul", "noul": 0.1, "confidence": 0.9}},
                "usage": {"total_input_tokens": 250, "total_output_tokens": 0},
            }
        )

    client = SimpleNamespace(
        models=SimpleNamespace(generate_content=generate_content),
        decisions=SimpleNamespace(create=create),
    )
    monkeypatch.setattr(signin, "google_client", lambda env: client)
    chat = google.chat(forecaster("google"), Setup.NATIVE, "the prompt", context())
    assert requests[0]["config"]["tools"] == [{"google_search": {}}]
    assert chat.request["contents"] == "the prompt"
    assert chat.request["config"]["tools"] == [{"google_search": {}}]
    # Addresses that are not forwarding links are asked nothing.
    assert chat.call == {**chat.call, "library": "google-genai", "resolved_links": {}}
    assert requests[0]["config"]["thinking_config"] == {"include_thoughts": True}

    reply = google.decide(forecaster("google", "decision"), "the state", "It is yes.", context())
    assert requests[1]["questions"] == {"forecast": {"type": "noul", "instructions": "It is yes."}}
    assert reply.probability == 0.1
    assert reply.model_version == "m-1"
    assert reply.billable == {"input": 250}


FORWARD = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/"


def test_google_names_a_page_by_the_address_its_forwarding_link_leads_to() -> None:
    asked: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append((request.method, str(request.url)))
        if request.url.path.endswith("/one"):
            return httpx.Response(302, headers={"location": "https://c.example/real"})
        if request.url.path.endswith("/get-only"):
            if request.method == "HEAD":
                return httpx.Response(405)
            return httpx.Response(302, headers={"location": "https://c.example/got"})
        if request.url.path.endswith("/odd"):
            return httpx.Response(302, headers={"location": "javascript:void(0)"})
        return httpx.Response(404)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    links = [
        FORWARD + "one",
        FORWARD + "one",
        FORWARD + "get-only",
        FORWARD + "gone",
        FORWARD + "odd",
        "https://elsewhere.example/grounding-api-redirect/one",
        "http://vertexaisearch.cloud.google.com/grounding-api-redirect/one",
        "https://user:pw@vertexaisearch.cloud.google.com/grounding-api-redirect/one",
        "https://vertexaisearch.cloud.google.com:8443/grounding-api-redirect/one",
        " " + FORWARD + "one",
        "https://[vertexaisearch",
    ]
    resolved = google.resolve(links, http)
    assert resolved == {
        FORWARD + "one": "https://c.example/real",
        FORWARD + "get-only": "https://c.example/got",
    }
    # Only the forwarding host is asked, once for each link, and nothing is followed.
    assert {url for _, url in asked} == {
        FORWARD + name for name in ("one", "get-only", "gone", "odd")
    }
    assert ("GET", FORWARD + "one") not in asked

    grounded = {
        "candidates": [
            {
                "grounding_metadata": {
                    "grounding_chunks": [
                        {"web": {"uri": FORWARD + "one", "title": "c.example"}},
                        {"web": {"uri": FORWARD + "gone", "title": "d.example"}},
                    ],
                    "grounding_supports": [{"grounding_chunk_indices": [0]}],
                }
            }
        ]
    }
    reply = google.read_chat(grounded, "m", resolved)
    assert [(s.url, s.cited) for s in reply.sources] == [
        ("https://c.example/real", True),
        (FORWARD + "gone", False),
    ]


def test_google_leaves_a_link_that_cannot_be_reached() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    asked: list[str] = []

    def counting(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return handler(request)

    http = httpx.Client(transport=httpx.MockTransport(counting))
    assert google.resolve([FORWARD + "one"], http) == {}
    # A host that keeps failing is given up on, so a run is not held up by it.
    assert google.resolve([FORWARD + str(n) for n in range(20)], http) == {}
    assert len(asked) == 1 + google.MAX_FAILURES_RUNNING


def test_google_stops_resolving_at_its_time_budget_and_survives_a_bad_answer() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/bad"):
            return httpx.Response(302, headers={"location": "https://[bad"})
        return httpx.Response(302, headers={"location": "https://c.example" + request.url.path})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    ticks = iter(range(0, 10_000, 40))
    links = [FORWARD + name for name in ("bad", "a", "b", "c", "d")]
    resolved = google.resolve(links, http, lambda: float(next(ticks)))
    # The clock reads 0, 40 and 80 inside the budget of 90 seconds, then 120.
    assert list(resolved) == [FORWARD + "a"]


# --- OpenRouter ---------------------------------------------------------------


def openrouter_http(
    answer: dict[str, Any], status: int = 200
) -> tuple[httpx.Client, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "oidc.example":
            return httpx.Response(200, json={"value": "jwt"})
        if request.url.path.endswith("/oauth/token"):
            return httpx.Response(200, json={"access_token": "access-" + SECRET})
        return httpx.Response(status, json=answer)

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


COMPLETION = {
    "model": "qwen/example-20261101",
    "choices": [
        {
            "finish_reason": "stop",
            "message": {
                "content": '{"probability": 0.55}',
                "reasoning": "Considered it.",
                "annotations": [
                    {
                        "type": "url_citation",
                        "url_citation": {
                            "url": "https://d.example/1",
                            "title": "D1",
                            "content": "An excerpt.",
                        },
                    }
                ],
            },
        }
    ],
    "usage": {
        "prompt_tokens": 800,
        "completion_tokens": 120,
        "cost": 0.0123,
        "server_tool_use": {"web_search_requests": 2},
    },
}


def test_openrouter_chat_pins_the_search_engine_and_records_the_reported_cost() -> None:
    http, seen = openrouter_http(COMPLETION)
    entry = forecaster("openrouter", options={"search_engine": "exa"})
    reply = openrouter.chat(entry, Setup.HOST_SEARCH, "the prompt", context(http))
    body = json.loads(seen[-1].content)
    assert seen[-1].url.path == "/api/v1/chat/completions"
    assert seen[-1].headers["Authorization"] == "Bearer access-" + SECRET
    assert body["tools"] == [{"type": "openrouter:web_search", "parameters": {"engine": "exa"}}]
    assert reply.model_version == "qwen/example-20261101"
    assert reply.cost_usd == 0.0123
    assert reply.search_count == 2
    assert reply.page_text and reply.reasoning_summary
    assert [(s.url, s.cited) for s in reply.sources] == [("https://d.example/1", True)]
    assert reply.tokens == {"prompt_tokens": 800, "completion_tokens": 120}


def test_openrouter_tools_off_sends_no_tools() -> None:
    http, seen = openrouter_http(COMPLETION)
    openrouter.chat(forecaster("openrouter"), Setup.TOOLS_OFF, "the prompt", context(http))
    assert "tools" not in json.loads(seen[-1].content)


def test_openrouter_exchanges_a_fresh_token_for_every_call() -> None:
    http, seen = openrouter_http(COMPLETION)
    for _ in range(2):
        openrouter.chat(forecaster("openrouter"), Setup.TOOLS_OFF, "the prompt", context(http))
    assert sum(request.url.path.endswith("/oauth/token") for request in seen) == 2


def test_openrouter_decision_sends_the_state_and_reads_the_probability() -> None:
    http, seen = openrouter_http(
        {
            "model": "typesafe/jev-1.16",
            "answers": {"forecast": {"type": "noul", "noul": 0.82, "confidence": 0.82}},
            "usage": {"input_tokens": 400, "output_tokens": 0, "cost": 0.00002},
        }
    )
    entry = forecaster("openrouter", "decision")
    reply = openrouter.decide(entry, "the state", "It is yes.", context(http))
    body = json.loads(seen[-1].content)
    assert seen[-1].url.path == "/api/v1/decisions"
    assert body == {
        "model": "m-1",
        "state": "the state",
        "questions": {"forecast": {"type": "noul", "instructions": "It is yes."}},
        "reference_date": "2026-12-31",
    }
    assert reply.probability == 0.82
    assert reply.cost_usd == 0.00002


@pytest.mark.parametrize(
    ("status", "answer"),
    [
        (404, {"error": {"message": "No endpoints found for m-1", "code": 404}}),
        (200, {"error": {"message": "provider returned error"}}),
        (502, {}),
    ],
)
def test_openrouter_failure_names_the_status_and_the_providers_reason(
    status: int, answer: dict[str, Any]
) -> None:
    http, _ = openrouter_http(answer, status)
    with pytest.raises(CallError) as raised:
        openrouter.chat(forecaster("openrouter"), Setup.TOOLS_OFF, "the prompt", context(http))
    assert raised.value.status_code == status
    assert (answer.get("error") or {}).get("message", "") in str(raised.value)
    assert SECRET not in str(raised.value)


# --- FutureSearch ---------------------------------------------------------------


class Service:
    """A stand-in for FutureSearch's API: one task that finishes after some polls."""

    def __init__(
        self,
        *,
        balance: float = 20.0,
        polls: int = 2,
        outcome: str = "completed",
        cost: float | None = 1.75,
        charged: float = 0.0,
    ) -> None:
        # What the balance falls by once a task is submitted.
        self.charged = charged
        self.balance = balance
        self.polls = polls
        self.outcome = outcome
        self.cost = cost
        self.requests: list[tuple[str, str, Any]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/v0")
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, path, body))
        assert request.headers["Authorization"] == "Bearer fs-" + SECRET
        if path == "/billing":
            balance = self.balance - (self.charged if "/operations/forecast" in self.paths() else 0)
            return httpx.Response(200, json={"current_balance_dollars": balance})
        if path == "/sessions":
            return httpx.Response(200, json={"session_id": "session-1"})
        if path == "/operations/forecast":
            return httpx.Response(200, json={"task_id": "task-1", "status": "pending"})
        if path == "/tasks/task-1/status":
            self.polls -= 1
            status = self.outcome if self.polls <= 0 else "running"
            return httpx.Response(200, json={"status": status, "error": "it broke"})
        if path == "/tasks/task-1/result":
            row = {"question": "q", "probability": 62, "rationale": "Because of the data."}
            return httpx.Response(200, json={"status": "completed", "data": [row]})
        if path == "/tasks/task-1/cost":
            state = "pending" if self.cost is None else "settled"
            return httpx.Response(200, json={"status": state, "cost_dollars": self.cost})
        if path == "/tasks/task-1/cancel":
            return httpx.Response(200, json={})
        return httpx.Response(404, json={"detail": "no such route"})

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))

    def paths(self) -> list[str]:
        return [path for _, path, _ in self.requests]


LOW = {"options": {"effort": "low", "max_cost_usd": 3.0, "world_model": "off"}}


def test_futuresearch_submits_one_question_and_records_probability_rationale_and_cost() -> None:
    service = Service()
    cap = SpendCap(12.0)
    entry = forecaster("futuresearch", "service", **LOW)
    reply = futuresearch.forecast(entry, make_question(), context(service.client(), cap))

    submitted = next(body for _, path, body in service.requests if path == "/operations/forecast")
    assert submitted["forecast_type"] == "binary"
    assert submitted["effort_level"] == "low"
    assert submitted["world_model"] == "off"
    assert submitted["session_id"] == "session-1"
    assert submitted["input"] == [
        {
            "question": "Will the example rate be cut by 2027-01-20?",
            "resolution_criteria": "Yes if the example bank announces a cut by the date.",
            "resolution_date": "2027-01-20",
            "background": "Resolution source: The example bank's press releases.",
        }
    ]
    # FutureSearch answers in whole percent.
    assert reply.probability == 0.62
    assert reply.final_message == "Because of the data."
    assert reply.cost_usd == 1.75
    assert cap.spent_usd == 1.75
    assert reply.request == submitted
    assert reply.call["session_id"] == "session-1" and reply.call["task_id"]


def test_futuresearch_is_not_called_once_the_cap_could_be_passed() -> None:
    service = Service()
    cap = SpendCap(4.0)
    cap.reserve(3.0)
    cap.settle(2.0, 3.0)
    with pytest.raises(CapReached, match=r"would pass the \$4\.00 cap"):
        futuresearch.forecast(
            forecaster("futuresearch", "service", **LOW),
            make_question(),
            context(service.client(), cap),
        )
    assert service.requests == []


def test_futuresearch_is_not_called_without_a_cap_or_with_too_small_a_balance() -> None:
    service = Service(balance=2.5)
    entry = forecaster("futuresearch", "service", **LOW)
    with pytest.raises(CapReached, match="only under a spend cap"):
        futuresearch.forecast(entry, make_question(), context(service.client()))
    with pytest.raises(CapReached, match="balance is below"):
        futuresearch.forecast(entry, make_question(), context(service.client(), SpendCap(12.0)))
    assert service.paths() == ["/billing"]
    # A question that was never submitted leaves the whole cap free.
    SpendCap(3.0).reserve(3.0)
    cap = SpendCap(3.0)
    with pytest.raises(CapReached):
        futuresearch.forecast(entry, make_question(), context(service.client(), cap))
    cap.reserve(3.0)


def test_a_cost_that_never_settles_counts_at_the_worst_case() -> None:
    service = Service(cost=None)
    cap = SpendCap(12.0)
    reply = futuresearch.forecast(
        forecaster("futuresearch", "service", **LOW),
        make_question(),
        context(service.client(), cap),
    )
    assert reply.probability == 0.62
    assert reply.cost_usd is None
    assert cap.spent_usd == 3.0


def test_a_failed_task_is_an_error_and_still_counts_against_the_cap() -> None:
    service = Service(outcome="failed")
    cap = SpendCap(12.0)
    with pytest.raises(CallError, match="failed: it broke"):
        futuresearch.forecast(
            forecaster("futuresearch", "service", **LOW),
            make_question(),
            context(service.client(), cap),
        )
    assert cap.spent_usd == 3.0


def test_a_task_still_running_at_the_time_limit_is_cancelled() -> None:
    service = Service(polls=10_000)
    cap = SpendCap(12.0)
    with pytest.raises(CallError, match="cancelled"):
        futuresearch.forecast(
            forecaster("futuresearch", "service", **LOW),
            make_question(),
            context(service.client(), cap),
        )
    assert service.paths()[-1] == "/tasks/task-1/cancel"
    assert cap.spent_usd == 3.0


def test_a_submit_that_never_answers_still_counts_against_the_cap() -> None:
    service = Service()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/operations/forecast"):
            raise httpx.ReadTimeout("no answer", request=request)
        return service.handler(request)

    cap = SpendCap(5.0)
    entry = forecaster("futuresearch", "service", **LOW)
    http = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(httpx.ReadTimeout):
        futuresearch.forecast(entry, make_question(), context(http, cap))
    # The task may be running for all the run knows, so its full reserve is spent.
    assert cap.spent_usd == 3.0
    with pytest.raises(CapReached):
        futuresearch.forecast(entry, make_question(), context(http, cap))


def test_a_bill_that_never_settles_is_read_from_the_fall_in_the_balance() -> None:
    service = Service(cost=None, charged=2.4)
    cap = SpendCap(12.0)
    reply = futuresearch.forecast(
        forecaster("futuresearch", "service", **LOW),
        make_question(),
        context(service.client(), cap),
    )
    assert reply.cost_usd == 2.4
    assert cap.spent_usd == 2.4


def test_a_cost_route_that_fails_counts_at_the_worst_case() -> None:
    service = Service()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/cost"):
            return httpx.Response(500, json={"detail": "down"})
        return service.handler(request)

    cap = SpendCap(12.0)
    reply = futuresearch.forecast(
        forecaster("futuresearch", "service", **LOW),
        make_question(),
        context(httpx.Client(transport=httpx.MockTransport(handler)), cap),
    )
    assert reply.cost_usd is None
    assert cap.spent_usd == 3.0


def test_a_fraction_where_whole_percent_is_documented_is_not_read_as_a_probability() -> None:
    result = {"data": [{"probability": 0.62, "rationale": "r"}]}
    assert futuresearch.read({}, result, None, "m").probability is None


def test_the_cap_holds_between_callers_at_once_and_refuses_an_amount_that_is_no_cap() -> None:
    cap = SpendCap(10.0)
    passed: list[int] = []

    def caller(index: int) -> None:
        try:
            cap.reserve(3.0)
        except CapReached:
            return
        passed.append(index)

    threads = [threading.Thread(target=caller, args=(index,)) for index in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    # Reserves count before they settle, so only three of twenty fit under ten.
    assert len(passed) == 3
    cap.release(3.0)
    cap.reserve(3.0)
    for amount in (float("nan"), float("inf"), -1.0):
        with pytest.raises(ValueError, match="finite amount"):
            SpendCap(amount)


def test_a_decision_probability_must_be_a_number_and_not_a_flag() -> None:
    data = {"answers": [{"type": "predicate", "probability": True}]}
    assert openai.read_decision(data, "m").probability is None


def test_futuresearch_refusal_names_the_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(402, json={"detail": "Insufficient balance"})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(CallError, match="Insufficient balance") as raised:
        futuresearch.forecast(
            forecaster("futuresearch", "service", **LOW),
            make_question(),
            context(http, SpendCap(12.0)),
        )
    assert raised.value.status_code == 402
    assert SECRET not in str(raised.value)


# --- Shared -------------------------------------------------------------------


def test_sources_are_merged_by_address_in_first_seen_order() -> None:
    listed = [
        ("https://e.example/1", None),
        ("https://e.example/2", "Two"),
        ("https://e.example/1", "One"),
    ]
    merged = merge_sources(listed, {"https://e.example/2", "https://e.example/9"})
    assert [(s.url, s.title, s.cited) for s in merged] == [
        ("https://e.example/1", "One", False),
        ("https://e.example/2", "Two", True),
        ("https://e.example/9", None, True),
    ]

from __future__ import annotations

from typing import Any

from crosscast import transcript
from crosscast.lineup import Kind, Provider
from tests import test_runners as fixtures


def outline(built: transcript.Transcript) -> list[str]:
    return [step.kind for step in built.steps]


def build(provider: str, stored: dict[str, Any], kind: str = "chat") -> transcript.Transcript:
    return transcript.build(Provider(provider), Kind(kind), stored)


def test_anthropic_steps_follow_the_turns_and_the_closing_prose_is_the_answer() -> None:
    hidden = {"type": "code_execution_tool_result", "content": {"encrypted_stdout": "x"}}
    filtering = {"type": "server_tool_use", "name": "code_execution", "input": {"code": "f()"}}
    search = fixtures.SEARCH_TURN | {
        "content": [*fixtures.SEARCH_TURN["content"], filtering, hidden, {"type": "new_kind"}]
    }
    built = build(
        "anthropic",
        {
            "request": {"messages": [{"role": "user", "content": "the prompt"}]},
            "response": [search, fixtures.ANSWER_TURN],
        },
    )
    assert built.ordered
    assert outline(built) == [
        "prompt",
        "thinking",
        "message",
        "search",
        "results",
        "code",
        "output",
        "other",
        "open",
        "page",
        "answer",
        "answer",
    ]
    steps = built.steps
    assert steps[0].text == "the prompt" and steps[1].text == "Plan the search."
    assert steps[3].queries == ["rate decision"]
    assert steps[4].urls == ["https://a.example/1", "https://a.example/2"]
    assert (steps[5].text, steps[5].note) == ("f()", "code_execution")
    # What a provider withholds is said, and a part not read is named.
    assert (steps[6].text, steps[6].note) == (None, "not readable")
    assert steps[7].note == "new_kind"
    assert steps[8].urls == steps[9].urls == ["https://a.example/3"]
    assert "".join(step.text or "" for step in steps[-2:]).endswith('{"probability": 0.4}')


def test_anthropic_says_when_thinking_is_withheld_or_a_tool_failed() -> None:
    turn = {
        "content": [
            {"type": "thinking", "thinking": ""},
            {"type": "redacted_thinking", "data": "x"},
            {"type": "web_search_tool_result", "content": {"error_code": "max_uses_exceeded"}},
            {"type": "web_fetch_tool_result", "content": {"error_code": "url_not_accessible"}},
        ]
    }
    built = build("anthropic", {"request": {}, "response": [turn]})
    assert [(step.kind, step.note) for step in built.steps] == [
        ("thinking", "withheld"),
        ("thinking", "withheld"),
        ("results", "failed: max_uses_exceeded"),
        ("page", "failed: url_not_accessible"),
    ]


def test_openai_steps_keep_page_opens_and_finds_and_only_the_last_message_answers() -> None:
    find = {
        "type": "web_search_call",
        "action": {"type": "find_in_page", "url": "https://b.example/2", "pattern": "basis points"},
    }
    output = list(fixtures.RESPONSE["output"])
    output.insert(3, find)
    built = build(
        "openai",
        {"request": {"input": "the prompt"}, "response": fixtures.RESPONSE | {"output": output}},
    )
    assert outline(built) == [
        "prompt",
        "thinking",
        "search",
        "results",
        "open",
        "find",
        "message",
        "answer",
    ]
    assert built.steps[2].queries == ["rate decision", "central bank calendar"]
    assert built.steps[3].urls == ["https://b.example/1"]
    assert (built.steps[5].text, built.steps[5].urls) == ("basis points", ["https://b.example/2"])
    assert built.steps[6].text == "Checking."
    assert built.steps[7].text == '{"probability": 0.6}'


def test_google_lists_searches_first_and_says_their_order_is_unknown() -> None:
    link = "https://c.example/1"
    built = build(
        "google",
        {
            "request": {"contents": "the prompt"},
            "call": {"resolved_links": {link: "https://real.example/page"}},
            "response": fixtures.GENERATED,
        },
    )
    assert not built.ordered
    assert outline(built) == ["prompt", "search", "results", "thinking", "answer"]
    assert built.steps[1].queries == ["q one", "q two"]
    assert built.steps[2].urls == ["https://real.example/page", "https://c.example/2"]
    assert built.steps[4].text == 'Answer: {"probability": 0.7}'


def test_openrouter_steps_hold_the_cited_pages_the_reasoning_and_the_answer() -> None:
    message = {
        "content": '{"probability": 0.55}',
        "reasoning": "Considered it.",
        "annotations": [
            {"type": "url_citation", "url_citation": {"url": "https://d.example/1"}},
        ],
    }
    built = build(
        "openrouter",
        {
            "request": {"messages": [{"role": "user", "content": "the prompt"}]},
            "response": {"choices": [{"message": message}]},
        },
    )
    assert not built.ordered
    assert outline(built) == ["prompt", "results", "thinking", "answer"]
    assert built.steps[1].urls == ["https://d.example/1"]


def test_a_decision_and_a_service_are_a_prompt_and_an_answer() -> None:
    decided = build(
        "google",
        {
            "request": {
                "input": "the state",
                "questions": {"forecast": {"type": "noul", "instructions": "It is yes."}},
            },
            "response": {"answers": {"forecast": {"type": "noul", "noul": 0.1}}},
        },
        "decision",
    )
    assert [(s.kind, s.text) for s in decided.steps] == [
        ("prompt", "the state"),
        ("prompt", "It is yes."),
        ("answer", '{"type": "noul", "noul": 0.1}'),
    ]
    served = build(
        "futuresearch",
        {
            "request": {"input": [{"question": "Will it?"}]},
            "response": {"result": {"data": [{"probability": 62, "rationale": "Because."}]}},
        },
        "service",
    )
    assert outline(served) == ["prompt", "answer"]
    assert (served.steps[1].text, served.steps[1].note) == ("Because.", "probability: 62")


def test_a_response_of_no_known_shape_is_an_empty_transcript_and_not_an_error() -> None:
    for provider in ("anthropic", "openai", "google", "openrouter"):
        for response in (None, "text", [1, "x", None], {"output": "x", "candidates": [3]}):
            odd = {"request": "x", "call": 5, "response": response}
            assert build(provider, odd).steps == []
    assert build("openai", {}, "decision").steps == []
    assert build("futuresearch", {"response": {"result": 4}}, "service").steps == []


def test_a_part_of_the_turn_that_is_not_read_is_named_and_never_dropped() -> None:
    parts = [
        {"executable_code": {"code": "1+1"}},
        {"thought": True, "thought_signature": "abc"},
        {"text": "The answer."},
    ]
    google = build(
        "google",
        {
            "response": {
                "candidates": [{"content": {"parts": parts}}],
                "prompt_feedback": {"block_reason": "SAFETY"},
            }
        },
    )
    assert [(s.kind, s.note) for s in google.steps] == [
        ("other", "executable_code"),
        ("other", "thought, thought_signature"),
        ("answer", None),
        ("other", "blocked: SAFETY"),
    ]

    message = {
        "role": "assistant",
        "content": None,
        "refusal": "I can't help with that.",
        "tool_calls": [{"id": "call-1"}],
        "reasoning_details": [],
        "annotations": [{"type": "file", "url_citation": {"url": "https://d.example/x"}}],
    }
    routed = build("openrouter", {"response": {"choices": [{"message": message}]}})
    assert [(s.kind, s.text, s.note) for s in routed.steps] == [
        ("other", "I can't help with that.", "refusal"),
        ("other", None, "tool_calls"),
    ]
    listed = {"role": "assistant", "content": [{"type": "text", "text": "x"}]}
    parts_only = build("openrouter", {"response": {"choices": [{"message": listed}]}})
    assert [(s.kind, s.note) for s in parts_only.steps] == [("other", "content")]

    output = [
        {"type": "web_search_call", "action": {"type": "screenshot"}},
        {"type": "web_search_call"},
        {"type": "message", "content": [{"type": "refusal", "refusal": "No."}]},
    ]
    refused = build("openai", {"response": {"output": output}})
    assert [(s.kind, s.text, s.note) for s in refused.steps] == [
        ("other", None, "web_search_call: screenshot"),
        ("other", None, "web_search_call: null"),
        # As the reader has it: a refusal is no answer text, and the step says why.
        ("answer", "", "refusal: No."),
    ]

    turn = {
        "content": [
            {"type": "server_tool_use", "name": "web_search", "input": {"query": None}},
            {
                "type": "bash_code_execution_tool_result",
                "content": {"stdout": "", "stderr": "boom", "return_code": 1},
            },
            {"type": "code_execution_tool_result", "content": {"error_code": "unavailable"}},
            {"type": "code_execution_tool_result", "content": {"stdout": "4", "return_code": 0}},
        ]
    }
    claude = build("anthropic", {"response": [turn]})
    assert [(s.kind, s.text, s.note) for s in claude.steps] == [
        ("other", '{"query": null}', "web_search input"),
        ("output", None, "return code 1: boom"),
        ("output", None, "failed: unavailable"),
        ("output", "4", None),
    ]

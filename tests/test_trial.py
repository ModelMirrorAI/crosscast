from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from crosscast import ids, paths, transcript, trial
from crosscast.cli import main, trial_providers
from crosscast.lineup import Forecaster, Provider
from crosscast.models import Forecast, Question, Setup, Source, Sources, Status, Usage
from crosscast.runners import futuresearch
from crosscast.runners.base import CapReached, Context, Reply, SpendCap
from crosscast.transcript import Transcript
from crosscast.validate import validate
from tests.conftest import REPO, make_question

SECRET = "s3cret-value"
TODAY = date(2026, 12, 31)
ROUND = ids.round_id(TODAY)
COMMIT = "a" * 40
PROMPTS = trial.Prompts.load(REPO / "prompts")
ANSWER = (
    "My reasoning.\n\n```json\n"
    '{"probability": 0.3, "summary": "Unlikely.", "key_factors": ["x"]}'
    "\n```"
)


def forecaster(kind: str = "chat", provider: str = "openai", **changes: Any) -> Forecaster:
    setups = {"chat": ["native"], "decision": ["tools-off"], "service": ["service"]}[kind]
    base = {
        "id": f"example-{kind}",
        "provider": provider,
        "kind": kind,
        "model": "m-1",
        "setups": setups,
    }
    return Forecaster.model_validate(base | changes)


def context(cap: SpendCap | None = None) -> Context:
    ticks = iter(range(0, 1_000_000, 7))
    return Context(
        env={"FUTURESEARCH_API_KEY": "fs-" + SECRET},
        http=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
        today=TODAY,
        cap=cap,
        sleep=lambda seconds: None,
        clock=lambda: float(next(ticks)),
    )


def chat_reply(message: str = ANSWER) -> Reply:
    return Reply(
        model_version="m-1-20261201",
        raw={"id": "resp-1"},
        request={"model": "m-1", "sent": TODAY, "input": "asked"},
        call={"request_ids": ["req-1"]},
        final_message=message,
        tokens={"input_tokens": 1_000_000, "output_tokens": 100_000},
        billable={"input": 1_000_000, "output": 100_000, "search": 2},
        search_count=2,
        queries=["a query"],
        sources=[Source(url="https://a.example", title="A", cited=True)],
        reasoning_summary=True,
        shape={"block:text": 1},
    )


def cell_of(
    tmp_path: Path, entry: Forecaster, setup: Setup, ctx: Context | None = None
) -> tuple[trial.Cell, Path]:
    cell = trial.run_cell(
        entry,
        setup,
        make_question(),
        PROMPTS,
        ctx or context(),
        code_version=COMMIT,
        out=tmp_path / "out",
        raw=tmp_path / "raw",
    )
    return cell, paths.cell_dir(
        tmp_path / "out", make_question().question_id, entry.id, setup, ROUND
    )


def test_the_prompts_carry_the_question_and_ask_for_the_answer_the_parser_reads() -> None:
    prompt = PROMPTS.fill(PROMPTS.forecast, make_question(), context())
    assert "Will the example rate be cut by 2027-01-20?" in prompt
    assert "Yes if the example bank announces a cut by the date." in prompt
    assert "The example bank's press releases." in prompt
    assert "Today's date is 2026-12-31" in prompt and "2027-01-20" in prompt
    assert '"probability": 0.0' in prompt and '"key_factors"' in prompt
    assert "{" + "today" + "}" not in prompt
    state = PROMPTS.fill(PROMPTS.decision_state, make_question(), context())
    assert "Will the example rate be cut" in state and "{" not in state
    assert PROMPTS.decision_statement == "The question resolves yes."


def test_the_committed_trial_questions_are_question_records_across_every_domain() -> None:
    questions = trial.load_questions(REPO / "config" / "trial-questions.json")
    assert len({question.domain for question in questions}) == 4
    assert all(question.question_id.startswith("q-trial-") for question in questions)
    assert all(question.resolves_by > TODAY for question in questions)


def test_an_ok_chat_forecast_writes_a_full_cell_outside_the_data_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts: list[str] = []

    def runner(entry: Forecaster, setup: Setup, prompt: str, ctx: Context) -> Reply:
        prompts.append(prompt)
        return chat_reply()

    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, runner)
    entry = forecaster(price={"input": 2.0, "output": 10.0, "search": 10.0})
    cell, directory = cell_of(tmp_path, entry, Setup.NATIVE)

    assert "Will the example rate be cut" in prompts[0]
    written = Forecast.model_validate_json((directory / paths.FORECAST_FILE).read_text())
    assert written == cell.forecast
    assert written.status is Status.OK and written.probability == 0.3
    assert written.summary == "Unlikely." and written.key_factors == ["x"]
    # The provider's response names the version; the lineup's name does not stand in.
    assert written.model_version == "m-1-20261201"
    assert (written.round_id, written.code_version) == (ROUND, COMMIT)

    usage = Usage.model_validate_json((directory / paths.USAGE_FILE).read_text())
    assert usage.cost_usd == pytest.approx(2.0 + 1.0 + 0.02)
    assert usage.search_count == 2 and usage.latency_seconds == 7.0
    sources = Sources.model_validate_json((directory / paths.SOURCES_FILE).read_text())
    assert sources.queries == ["a query"] and sources.sources[0].cited
    assert (directory / paths.FINAL_MESSAGE_FILE).read_text() == ANSWER + "\n"
    assert cell.capture == trial.Capture(
        detail=None,
        cost_basis="list-price",
        queries=1,
        sources=1,
        cited=1,
        page_text=False,
        reasoning_summary=True,
        shape={"block:text": 1},
        steps={"prompt": 1},
    )
    stored = (directory / paths.CAPTURE_FILE).read_text()
    assert trial.Capture.model_validate_json(stored).shape == {"block:text": 1}
    # A capture written before the count existed still reads.
    earlier = json.dumps({k: v for k, v in json.loads(stored).items() if k != "shape"})
    assert trial.Capture.model_validate_json(earlier).shape == {}

    raw = paths.cell_dir(tmp_path / "raw", written.question_id, entry.id, Setup.NATIVE, ROUND)
    response = (raw / paths.RESPONSE_FILE).read_bytes()
    assert json.loads(response) == {
        "request": {"model": "m-1", "sent": "2026-12-31", "input": "asked"},
        "call": {"request_ids": ["req-1"]},
        "response": {"id": "resp-1"},
    }
    assert written.transcript_sha256 == hashlib.sha256(response).hexdigest()
    # A request that cannot be written is noted and never costs the forecast.
    odd: dict[Any, Any] = {("a", "b"): 1}
    assert trial._plain(odd) == {"unwritable": "{('a', 'b'): 1}"}
    # Its transcript is built from the stored text and kept beside it.
    built = Transcript.model_validate_json((raw / paths.TRANSCRIPT_FILE).read_text())
    assert cell.capture.steps == dict(Counter(step.kind for step in built.steps))
    assert not list((tmp_path / "out").rglob(paths.TRANSCRIPT_FILE))
    # The raw response is kept apart from the records, for object storage only.
    assert not list((tmp_path / "out").rglob(paths.RESPONSE_FILE))


def test_a_trial_cell_has_the_shape_of_a_live_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, lambda *args: chat_reply())
    _, directory = cell_of(tmp_path, forecaster(), Setup.NATIVE)
    (directory / paths.CAPTURE_FILE).unlink()
    data = tmp_path / "data"
    question = make_question()
    paths.question_dir(data, question.question_id).mkdir(parents=True)
    (paths.question_dir(data, question.question_id) / paths.QUESTION_FILE).write_text(
        question.model_dump_json()
    )
    paths.live_root(data).parent.mkdir(parents=True)
    (tmp_path / "out").rename(paths.live_root(data))
    assert validate(data) == []


def test_a_reply_without_a_usable_answer_is_a_failed_forecast_with_its_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, lambda *args: chat_reply("About 30%."))
    cell, directory = cell_of(tmp_path, forecaster(), Setup.NATIVE)
    assert cell.forecast.status is Status.FAILED and cell.forecast.probability is None
    assert cell.capture.detail == "no JSON answer with a probability in the final message"
    # No price in the lineup and none from the provider: recorded as unknown, not guessed.
    assert cell.capture.cost_basis == "none" and cell.usage is not None
    assert cell.usage.cost_usd == 0.0
    assert (directory / paths.FINAL_MESSAGE_FILE).read_text() == "About 30%.\n"


def test_a_call_that_raises_is_a_failed_forecast_naming_the_error_without_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Denied(Exception):
        status_code = 403

    def runner(*args: Any) -> Reply:
        raise Denied(f"model m-1 is limited to verified customers\n(key fs-{SECRET})" + "x" * 900)

    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, runner)
    cell, directory = cell_of(tmp_path, forecaster(), Setup.NATIVE)
    assert cell.forecast.status is Status.FAILED
    assert cell.forecast.model_version == "m-1"
    detail = cell.capture.detail or ""
    assert detail.startswith("Denied, HTTP 403, model m-1 is limited to verified customers (key ")
    assert SECRET not in detail and "[secret]" in detail
    assert len(detail) < 450
    assert sorted(path.name for path in directory.iterdir()) == ["capture.json", "forecast.json"]
    assert not (tmp_path / "raw").exists()


def test_minted_tokens_are_struck_from_an_error_by_their_shape() -> None:
    env = {"ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request-" + SECRET}
    error = RuntimeError(
        f"rejected Authorization: Bearer abc.def-123 for eyJhbGciOi.eyJzdWIi.c2lnbg "
        f"and sk-proj-0123456789 with request-{SECRET}"
    )
    detail = trial.describe(error, env)
    for leaked in ("abc.def-123", "eyJhbGciOi", "sk-proj-0123456789", SECRET):
        assert leaked not in detail
    assert detail.count("[secret]") == 4


def test_a_reply_that_cannot_be_recorded_is_a_failed_forecast_and_the_lane_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def runner(*args: Any) -> Reply:
        reply = chat_reply()
        # No usage record takes a negative cost.
        reply.cost_usd = -1.0
        return reply

    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, runner)
    cell, directory = cell_of(tmp_path, forecaster(), Setup.NATIVE)
    assert cell.forecast.status is Status.FAILED
    assert (cell.capture.detail or "").startswith("the reply could not be recorded: ")
    assert {"capture.json", "forecast.json"} <= {path.name for path in directory.iterdir()}


def test_a_response_that_marks_no_citations_has_no_cited_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def runner(*args: Any) -> Reply:
        reply = chat_reply()
        reply.marks_citations = False
        return reply

    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, runner)
    cell, _ = cell_of(tmp_path, forecaster(), Setup.NATIVE)
    assert cell.capture.sources == 1 and cell.capture.cited is None
    row = next(line for line in trial.report([cell]).splitlines() if "example-chat" in line)
    # Sources are counted; the cited column is empty, not zero.
    assert row.split(" | ")[10:12] == ["1.00", "-"]


def test_a_refusal_is_recorded_as_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    reply = chat_reply()
    reply.refused = True
    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, lambda *args: reply)
    cell, _ = cell_of(tmp_path, forecaster(), Setup.NATIVE)
    assert cell.forecast.status is Status.REFUSED and cell.forecast.probability is None


def test_a_decision_model_gets_the_state_and_its_own_probability_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str]] = []

    def runner(entry: Forecaster, state: str, statement: str, ctx: Context) -> Reply:
        calls.append((state, statement))
        return Reply(model_version="d-1", raw={}, probability=0.9, cost_usd=0.0004)

    monkeypatch.setitem(trial.DECISION, Provider.OPENROUTER, runner)
    entry = forecaster("decision", "openrouter")
    cell, directory = cell_of(tmp_path, entry, Setup.TOOLS_OFF)
    assert "Will the example rate be cut" in calls[0][0]
    assert calls[0][1] == "The question resolves yes."
    assert cell.forecast.status is Status.OK and cell.forecast.probability == 0.9
    assert cell.capture.cost_basis == "provider" and cell.usage is not None
    assert cell.usage.cost_usd == 0.0004
    assert not (directory / paths.FINAL_MESSAGE_FILE).exists()


@pytest.mark.parametrize("probability", [None, 1.5])
def test_a_decision_without_a_usable_probability_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, probability: float | None
) -> None:
    reply = Reply(model_version="d-1", raw={}, probability=probability)
    monkeypatch.setitem(trial.DECISION, Provider.OPENROUTER, lambda *args: reply)
    cell, _ = cell_of(tmp_path, forecaster("decision", "openrouter"), Setup.TOOLS_OFF)
    assert cell.forecast.status is Status.FAILED
    assert cell.capture.detail == "the response carries no usable probability"


def test_a_question_skipped_for_the_spend_cap_is_a_failed_forecast_saying_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: Any) -> Reply:
        raise CapReached("not run: $9.00 spent and up to $5.00 more would pass the $12.00 cap")

    monkeypatch.setattr(futuresearch, "forecast", refuse)
    cell, _ = cell_of(
        tmp_path,
        forecaster("service", "futuresearch", options={"max_cost_usd": 5.0}),
        Setup.SERVICE,
    )
    assert cell.forecast.status is Status.FAILED
    assert cell.capture.detail == (
        "not run: $9.00 spent and up to $5.00 more would pass the $12.00 cap"
    )


def test_services_go_question_by_question_and_stop_at_the_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[tuple[str, str]] = []

    def service(entry: Forecaster, question: Question, ctx: Context) -> Reply:
        assert ctx.cap is not None
        worst = entry.number("max_cost_usd", 5.0)
        ctx.cap.reserve(worst)
        order.append((question.question_id, entry.id))
        ctx.cap.settle(worst, worst)
        return Reply(model_version=entry.model, raw={}, probability=0.5, cost_usd=worst)

    monkeypatch.setattr(futuresearch, "forecast", service)
    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, lambda *args: chat_reply())
    high = forecaster("service", "futuresearch", id="fs-high", options={"max_cost_usd": 5.0})
    low = forecaster("service", "futuresearch", id="fs-low", options={"max_cost_usd": 3.0})
    first = make_question()
    second = first.model_copy(update={"question_id": "q-second"})
    cells = trial.run(
        [high, forecaster(), low],
        [first, second],
        PROMPTS,
        context(SpendCap(12.0)),
        code_version=COMMIT,
        out=tmp_path / "out",
        raw=tmp_path / "raw",
        workers=4,
    )
    assert order == [
        (first.question_id, "fs-high"),
        (first.question_id, "fs-low"),
        ("q-second", "fs-low"),
    ]
    assert len(cells) == 6
    skipped = [cell for cell in cells if cell.forecast.status is Status.FAILED]
    assert [(c.forecast.question_id, c.forecast.forecaster) for c in skipped] == [
        ("q-second", "fs-high")
    ]
    assert trial.read_cells([tmp_path / "out"]) == sorted(
        cells, key=lambda c: (c.forecast.question_id, c.forecast.forecaster)
    )


def test_the_report_shows_each_forecaster_and_every_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    replies = iter([chat_reply(), chat_reply("No number, with a `tick`.")])
    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, lambda *args: next(replies))
    entry = forecaster(price={"input": 2.0, "output": 10.0, "search": 10.0})
    second = make_question().model_copy(update={"question_id": "q-second"})
    cells = trial.run(
        [entry],
        [make_question(), second],
        PROMPTS,
        context(),
        code_version=COMMIT,
        out=tmp_path / "out",
        raw=tmp_path / "raw",
        workers=1,
    )
    text = trial.report(cells)
    row = next(line for line in text.splitlines() if line.startswith("| example-chat"))
    assert row.split(" | ")[1:8] == [
        "native",
        "m-1-20261201",
        "1/2",
        "0.30",
        "3.02",
        "list-price",
        "7.00",
    ]
    assert "Recorded cost of every call: $6.04." in text
    assert "- example-chat / native / q-second: failed, `no JSON answer" in text
    assert "Response parts:" in text
    assert "- example-chat / native / q-second: `block:text` 1" in text
    assert "Transcript steps:" in text
    assert "- example-chat / native / q-second: `prompt` 1" in text


def test_a_transcript_that_cannot_be_built_leaves_the_forecast_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: Any) -> Any:
        raise RuntimeError("no transcript")

    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, lambda *args: chat_reply())
    monkeypatch.setattr(transcript, "build", broken)
    cell, directory = cell_of(tmp_path, forecaster(), Setup.NATIVE)
    assert cell.forecast.status is Status.OK and cell.forecast.probability == 0.3
    assert cell.capture.steps == {} and cell.capture.unread == []
    assert (
        trial.Capture.model_validate_json((directory / paths.CAPTURE_FILE).read_text()).steps == {}
    )
    assert list((tmp_path / "raw").rglob(paths.RESPONSE_FILE))
    assert not list((tmp_path / "raw").rglob(paths.TRANSCRIPT_FILE))


def test_the_report_names_the_parts_a_transcript_did_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reply = chat_reply()
    reply.raw = {"output": [{"type": "image_generation_call"}]}
    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, lambda *args: reply)
    cell, _ = cell_of(tmp_path, forecaster(), Setup.NATIVE)
    assert cell.capture.unread == ["image_generation_call"]
    assert "`other` 1, `prompt` 1 (not read: `image_generation_call`)" in trial.report([cell])


def test_cli_and_lineup_name_the_same_providers() -> None:
    assert trial_providers() == sorted(provider.value for provider in Provider)


def test_cli_runs_a_trial_and_reports_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, lambda *args: chat_reply())
    out = tmp_path / "out"
    arguments = [
        "trial",
        "run",
        "--lineup",
        str(REPO / "config" / "lineup.toml"),
        "--questions",
        str(REPO / "config" / "trial-questions.json"),
        "--prompts",
        str(REPO / "prompts"),
        "--out",
        str(out),
        "--raw",
        str(tmp_path / "raw"),
        "--provider",
        "openai",
        "--only",
        "openai-luna, openai-nano",
        "--limit",
        "1",
        "--code-version",
        COMMIT,
    ]
    assert main(arguments) == 0
    assert len(list(out.rglob(paths.FORECAST_FILE))) == 2
    assert "| openai-luna | native |" in capsys.readouterr().out

    summary = tmp_path / "summary.md"
    assert main(["trial", "report", str(out), "--summary", str(summary)]) == 0
    assert summary.read_text() == capsys.readouterr().out
    assert "| openai-nano | native |" in summary.read_text()


def test_cli_fails_when_nothing_came_back_and_refuses_bad_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*args: Any) -> Reply:
        raise RuntimeError("sign-in refused")

    monkeypatch.setitem(trial.CHAT, Provider.OPENAI, broken)
    base = ["trial", "run", "--out", str(tmp_path / "o"), "--raw", str(tmp_path / "r")]
    here = ["--lineup", str(REPO / "config/lineup.toml"), "--prompts", str(REPO / "prompts")]
    here += ["--questions", str(REPO / "config/trial-questions.json")]
    one = ["--only", "openai-luna", "--limit", "1"]
    assert main([*base, *here, *one, "--code-version", COMMIT]) == 1
    assert "RuntimeError, sign-in refused" in capsys.readouterr().out
    assert main([*base, *here, *one, "--code-version", "abc"]) == 2
    assert main([*base, *here, "--only", "nobody", "--code-version", COMMIT]) == 2
    assert "not in the lineup: nobody" in capsys.readouterr().err
    for cap in ("nan", "inf", "-1"):
        assert main([*base, *here, *one, "--futuresearch-cap", cap, "--code-version", COMMIT]) == 2
    assert "finite amount" in capsys.readouterr().err

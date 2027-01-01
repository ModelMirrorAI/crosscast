"""The ``crosscast`` command."""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from crosscast import freeze_record, schemas
from crosscast.validate import validate


def _report(problems: list[str], ok: str) -> int:
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(f"{len(problems)} problem(s)", file=sys.stderr)
        return 1
    print(ok)
    return 0


def signin_providers() -> list[str]:
    # Named here so that parsing arguments does not import the provider SDKs,
    # which are installed only where a provider is called.
    return ["anthropic", "futuresearch", "google", "openai", "openrouter"]


def trial_providers() -> list[str]:
    return ["anthropic", "futuresearch", "google", "openai", "openrouter"]


def _trial(args: argparse.Namespace) -> int:
    from crosscast import lineup, trial
    from crosscast.models import Status
    from crosscast.runners.base import Context, SpendCap

    if args.trial_command == "report":
        text = trial.report(trial.read_cells(args.roots))
        print(text, end="")
        if args.summary is not None:
            with args.summary.open("a", encoding="utf-8") as summary:
                summary.write(text)
        return 0

    # Imported here so that the record commands and the report run without it.
    import httpx

    try:
        cap = SpendCap(args.futuresearch_cap)
    except ValueError as error:
        print(f"--futuresearch-cap: {error}", file=sys.stderr)
        return 2

    if not re.fullmatch(r"[0-9a-f]{40}", args.code_version):
        print("--code-version must be the full commit of this checkout", file=sys.stderr)
        return 2
    only = (
        frozenset()
        if args.only.strip() in {"", "all"}
        else frozenset(part.strip() for part in args.only.split(",") if part.strip())
    )
    provider = lineup.Provider(args.provider) if args.provider else None
    try:
        forecasters = lineup.load(args.lineup).select(provider, only)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    questions = trial.load_questions(args.questions)
    if args.limit > 0:
        questions = questions[: args.limit]
    if not forecasters or not questions:
        print("nothing to run: no forecaster or no question selected")
        return 0
    with httpx.Client(timeout=httpx.Timeout(60.0)) as http:
        ctx = Context(
            env=os.environ,
            http=http,
            today=datetime.now(UTC).date(),
            cap=cap,
        )
        cells = trial.run(
            forecasters,
            questions,
            trial.Prompts.load(args.prompts),
            ctx,
            code_version=args.code_version,
            out=args.out,
            raw=args.raw,
            workers=args.workers,
        )
    print(trial.report(cells), end="")
    if any(forecaster.kind is lineup.Kind.SERVICE for forecaster in forecasters):
        # A task that was billed and then failed has no usage record, so the
        # amount held against the cap is the figure to compare with the bill.
        print(
            f"\nCounted against the FutureSearch cap: ${cap.spent_usd:.2f} of ${cap.limit_usd:.2f}."
        )
    # Failed and refused forecasts are findings, so they do not fail the run.
    # A run with no forecast that is ok means the job itself is broken, or
    # that it was started with nothing it could do.
    return 0 if any(cell.forecast.status is Status.OK for cell in cells) else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="crosscast", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    validate_cmd = commands.add_parser("validate", help="check every record under a data directory")
    validate_cmd.add_argument("data", type=Path, nargs="?", default=Path("data"))

    export_cmd = commands.add_parser("export-schemas", help="write the record schemas")
    export_cmd.add_argument("--dir", type=Path, default=Path("schemas"))
    export_cmd.add_argument("--check", action="store_true", help="fail on drift; write nothing")

    freeze_cmd = commands.add_parser("freeze-record", help="check the freeze record's form")
    freeze_cmd.add_argument("path", type=Path, nargs="?", default=Path("docs/freeze-record.md"))

    signin_cmd = commands.add_parser("signin-check", help="sign in to one provider and call it")
    signin_cmd.add_argument("provider", choices=sorted(signin_providers()))
    signin_cmd.add_argument("--model", default="", help="the model to call, where one is called")

    trial_cmd = commands.add_parser("trial", help="rehearse a round's forecasts on staging")
    trial_cmds = trial_cmd.add_subparsers(dest="trial_command", required=True)
    run_cmd = trial_cmds.add_parser("run", help="forecast the test questions and write the cells")
    run_cmd.add_argument("--lineup", type=Path, default=Path("config/lineup.toml"))
    run_cmd.add_argument("--questions", type=Path, default=Path("config/trial-questions.json"))
    run_cmd.add_argument("--prompts", type=Path, default=Path("prompts"))
    run_cmd.add_argument("--out", type=Path, required=True, help="where the cells are written")
    run_cmd.add_argument("--raw", type=Path, required=True, help="where raw responses are written")
    run_cmd.add_argument("--provider", choices=sorted(trial_providers()))
    run_cmd.add_argument("--only", default="all", help="forecaster ids, comma-separated, or all")
    run_cmd.add_argument("--limit", type=int, default=0, help="use only the first N questions")
    run_cmd.add_argument("--workers", type=int, default=6, help="forecasters called at once")
    run_cmd.add_argument(
        "--futuresearch-cap",
        type=float,
        default=0.0,
        help="the most this run may spend with FutureSearch, in dollars; 0 skips it",
    )
    run_cmd.add_argument("--code-version", default=os.environ.get("GITHUB_SHA", ""))
    report_cmd = trial_cmds.add_parser("report", help="summarize the cells of a trial")
    report_cmd.add_argument("roots", type=Path, nargs="+")
    report_cmd.add_argument("--summary", type=Path, help="also append the report to this file")

    args = parser.parse_args(argv)
    if args.command == "trial":
        return _trial(args)
    if args.command == "signin-check":
        from crosscast import signin

        result = signin.run(args.provider, args.model, os.environ)
        print(result.line())
        return 0 if result.ok else 1
    if args.command == "validate":
        return _report(validate(args.data), f"{args.data}: valid")
    if args.command == "export-schemas":
        if args.check:
            return _report(schemas.drift(args.dir), f"{args.dir}: up to date")
        schemas.export(args.dir)
        print(f"{args.dir}: written")
        return 0
    return _report(freeze_record.check(args.path), f"{args.path}: well formed")


if __name__ == "__main__":
    sys.exit(main())

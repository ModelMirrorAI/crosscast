"""The ``crosscast`` command."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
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

    args = parser.parse_args(argv)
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

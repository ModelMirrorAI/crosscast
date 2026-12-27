#!/usr/bin/env bash
# The checks a change must pass, in the order CI runs them. With no arguments
# every stage runs; name stages to run a subset. CI calls this same script, so
# what the gate means is defined here and nowhere else.
set -euo pipefail
cd "$(dirname "$0")/.."

STAGES=(lock lint types test data schemas record)

run_stage() {
  case "$1" in
    lock) uv lock --check ;;
    lint) uv run ruff format --check . && uv run ruff check . ;;
    types) uv run mypy ;;
    test) uv run pytest ;;
    data) uv run crosscast validate data ;;
    schemas) uv run crosscast export-schemas --check ;;
    record) uv run crosscast freeze-record ;;
  esac
}

if [ "$#" -eq 0 ]; then set -- "${STAGES[@]}"; fi

for stage in "$@"; do
  known=0
  for name in "${STAGES[@]}"; do
    if [ "$name" = "$stage" ]; then known=1; fi
  done
  if [ "$known" -eq 0 ]; then
    echo "unknown stage: $stage (stages: ${STAGES[*]})" >&2
    exit 2
  fi
done

for stage in "$@"; do
  echo "== $stage"
  run_stage "$stage"
done

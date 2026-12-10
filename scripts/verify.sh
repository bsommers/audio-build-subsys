#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

TIER=""
PROVIDER=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --tier)
      TIER="${2:-}"
      shift 2
      ;;
    --provider)
      PROVIDER="${2:-}"
      shift 2
      ;;
    -h|--help)
      echo "Usage: scripts/verify.sh [--tier <smoke|unit|contract|integration|system|security|perf|stress|live|all>] [--provider <id>]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

PYTEST_ARGS=()
if [[ -n "$PROVIDER" ]]; then
  PYTEST_ARGS+=(-k "$PROVIDER")
fi

if [[ -z "$TIER" ]]; then
  uv run --group dev ruff check src tests
  uv run --group dev mypy src
  uv run --group dev pytest -m "not perf and not stress and not live" "${PYTEST_ARGS[@]}"
  exit 0
fi

case "$TIER" in
  live)
    if [[ "${AUDIO_BUILD_LIVE:-0}" != "1" ]]; then
      echo "Refusing to run live tier without AUDIO_BUILD_LIVE=1" >&2
      exit 2
    fi
    uv run --group dev pytest tests/live -m live "${PYTEST_ARGS[@]}"
    ;;
  all)
    uv run --group dev ruff check src tests
    uv run --group dev mypy src
    if [[ "${AUDIO_BUILD_LIVE:-0}" == "1" ]]; then
      uv run --group dev pytest "${PYTEST_ARGS[@]}"
    else
      uv run --group dev pytest -m "not live" "${PYTEST_ARGS[@]}"
    fi
    ;;
  smoke|unit|contract|integration|system|security|perf|stress)
    if [[ -d "tests/$TIER" ]] && find "tests/$TIER" -name 'test_*.py' -print -quit | grep -q .; then
      uv run --group dev pytest "tests/$TIER" "${PYTEST_ARGS[@]}"
    else
      uv run --group dev pytest -m "$TIER" "${PYTEST_ARGS[@]}"
    fi
    ;;
  *)
    echo "Invalid tier: $TIER" >&2
    exit 2
    ;;
esac

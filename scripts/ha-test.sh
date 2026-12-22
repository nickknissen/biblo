#!/usr/bin/env bash
# Runs CI's ha-test job: ty, mypy --strict, then pytest tests/ha, in .venv-ha so the
# development environment in .venv is left alone. Pass pytest arguments after it.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
export UV_PROJECT_ENVIRONMENT=.venv-ha UV_PYTHON=3.14.9

uv sync -q --locked --no-default-groups --group ha
uv run --no-sync ty check custom_components tests/ha
uv run --no-sync mypy --strict --explicit-package-bases custom_components/biblo
uv run --no-sync pytest -p no:cacheprovider tests/ha "$@"

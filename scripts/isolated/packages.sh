#!/usr/bin/env bash
# Run from a fresh OpenSandbox with only the public catalog and job inputs.
set -euo pipefail
umask 077
cd /work
home="$(mktemp -d)"
trap 'rm -rf -- "$home"' EXIT
export HOME="$home" DOCKER_CONFIG="$home/.docker" GIT_TERMINAL_PROMPT=0
export PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

python -m unittest discover -s job -p test_catalog.py
uv run --no-project --no-config --isolated --python "$(command -v python)" \
  --with PyYAML==6.0.3 python /work/job/packages.py

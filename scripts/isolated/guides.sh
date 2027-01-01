#!/usr/bin/env bash
# Run in a fresh OpenSandbox. Split fetch and build only to stage reviewed guide inputs.
set -euo pipefail
umask 077
cd /work
export PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
phase=${1:-all}
case "$phase" in
  all|fetch)
    export DEBIAN_FRONTEND=noninteractive
    apt-get -qq update
    apt-get -qq install -y --no-install-recommends nodejs libpango-1.0-0 libpangoft2-1.0-0
    python job/guides.py fetch
    uv sync --locked --project guides/resana-core-temp --python "$(command -v python)"
    if [[ "$phase" == fetch ]]; then exit 0; fi
    ;;
  build) ;;
  *) echo "Usage: bash guides.sh [fetch|build]" >&2; exit 2 ;;
esac

cd guides
exec resana-core-temp/.venv/bin/python /work/job/guides.py build

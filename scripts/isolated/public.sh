#!/usr/bin/env bash
# Public pages only. No outside accounts, browser service or application data.
set -euo pipefail
umask 077
cd /work
[[ -s .resana-opensandbox && ! -e /var/run/docker.sock && $(id -u) == 0 ]]
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 TZ=UTC CI=true
export UV_PYTHON_DOWNLOADS=never PYTHONDONTWRITEBYTECODE=1 NEXT_TELEMETRY_DISABLED=1
export NODE_OPTIONS=--max-old-space-size=3000 GOMAXPROCS=2 RAYON_NUM_THREADS=2
(
  umask 022
  apt-get -qq install -y --no-install-recommends chromium fonts-dejavu-core fonts-noto-core
)
work=$(mktemp -d /work/pages.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
export HOME="$work"
uv venv "$work/reader" --python "$(command -v python)"
uv pip install --python "$work/reader/bin/python" playwright==1.65.3
timeout -k 15s 42m "$work/reader/bin/python" -B -u job/public.py

#!/usr/bin/env bash
# Dedicated, credential-free OpenSandbox job. Staging supplies only public Git revisions.
set +x
set -euo pipefail
umask 077
[[ "$PWD" == /work && $(id -u) == 0 && ! -e /var/run/docker.sock ]]
[[ -f .resana-opensandbox && ! -L .resana-opensandbox ]]
python -B - <<'PY'
from pathlib import Path
import json, os, re, sys

runtime = json.loads(Path("output/runtime.json").read_text())
assert sys.version_info[:2] == (3, 14) and not sys.flags.optimize
assert runtime["task"] == "shared-nav" and runtime["arch"] == "x86_64" and runtime["opensandbox"]
assert re.fullmatch("[a-f0-9-]{36}", Path(".resana-opensandbox").read_text().strip())
assert not any(os.getenv(v) for v in (
    "GITHUB_TOKEN", "GH_TOKEN", "OPENROUTER_API_KEY", "CORE_AI_OPENROUTER_API_KEY",
    "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
))
PY

export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 TZ=UTC
export UV_PYTHON_DOWNLOADS=never UV_CONCURRENT_BUILDS=1 PYTHONDONTWRITEBYTECODE=1
export CI=true NEXT_TELEMETRY_DISABLED=1 PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
export NODE_OPTIONS=--max-old-space-size=2560 GOMAXPROCS=2 RAYON_NUM_THREADS=2
printf '%s\n' '{"passed":false,"phase":"packages"}' >output/shared-nav.json
(
  umask 022
  apt-get -qq install -y --no-install-recommends postgresql-17 postgresql-client-17 \
    util-linux valkey-server chromium fontconfig fonts-dejavu-core fonts-noto-core \
    libmagic1 libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 libcairo2
)
work=$(mktemp -d /work/shared-nav.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
export HOME="$work"
curl -fsSL --retry 3 --max-time 120 \
  https://github.com/axllent/mailpit/releases/download/v1.35.1/mailpit-linux-amd64.tar.gz -o "$work/mailpit.tar.gz"
echo "f4c0d62fcb32faa9747037990dc7667a255224055c9ed482511448fd85e94e20  $work/mailpit.tar.gz" | sha256sum -c -
tar -xzf "$work/mailpit.tar.gz" --no-same-owner -C /work mailpit
timeout -k 15s 43m python -B -u job/shared_nav.py

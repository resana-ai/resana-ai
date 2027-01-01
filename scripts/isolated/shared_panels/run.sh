#!/usr/bin/env bash
# Stage this overlay as job/shared_panels in a fresh isolated launcher workspace.
set +x
set -euo pipefail
umask 077
[[ "$PWD" == /work && "$#" == 0 && $(id -u) == 0 && ! -e /var/run/docker.sock ]]
[[ -z "$(printenv PYTHONOPTIMIZE || true)" ]]
[[ -s .resana-opensandbox && ! -L .resana-opensandbox ]]
[[ -s output/runtime.json && ! -L output/runtime.json ]]
python -B - <<'PY'
import json, os, re, sys
from pathlib import Path

assert sys.version_info[:2] == (3, 14) and not sys.flags.optimize
assert re.fullmatch("[a-f0-9-]{36}", Path(".resana-opensandbox").read_text().strip())
runtime = json.loads(Path("output/runtime.json").read_bytes())
assert runtime["task"] == "shared-panels" and runtime["arch"] == "x86_64" and runtime["opensandbox"]
assert not any(os.environ.get(k) for k in (
    "GITHUB_ACTIONS", "GITHUB_TOKEN", "GH_TOKEN", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY", "CORE_AI_OPENROUTER_API_KEY",
))
PY

export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 TZ=UTC
export UV_PYTHON_DOWNLOADS=never UV_CONCURRENT_BUILDS=1 PYTHONDONTWRITEBYTECODE=1
export PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 NEXT_TELEMETRY_DISABLED=1 CI=true
export GOMAXPROCS=2 RAYON_NUM_THREADS=2 NODE_OPTIONS=--max-old-space-size=2560
scratch=$(mktemp -d /work/shared-panels.XXXXXXXX)
trap 'rm -rf -- "$scratch"' EXIT
export HOME="$scratch"
printf '%s\n' '{"passed":false,"phase":"packages"}' >output/shared-panels.json
(
  umask 022
  apt-get -qq install -y --no-install-recommends postgresql-17 postgresql-client-17 \
    util-linux valkey-server chromium fontconfig fonts-dejavu-core fonts-noto-core \
    libmagic1 libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 libcairo2
)
printf '%s\n' '{"passed":false,"phase":"mailpit"}' >output/shared-panels.json
curl --disable -fsSL --retry 3 --max-time 120 \
  https://github.com/axllent/mailpit/releases/download/v1.35.1/mailpit-linux-amd64.tar.gz \
  -o "$scratch/mailpit.tar.gz"
echo "f4c0d62fcb32faa9747037990dc7667a255224055c9ed482511448fd85e94e20  $scratch/mailpit.tar.gz" | sha256sum -c -
tar -xzf "$scratch/mailpit.tar.gz" --no-same-owner -C /work mailpit
timeout -k 15s 40m python -B -u job/shared_panels/launch.py

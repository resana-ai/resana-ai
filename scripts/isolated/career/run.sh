#!/usr/bin/env bash
# The isolated launcher has already checked out the four public revisions.
set +x
set -euo pipefail
umask 077
[[ "$PWD" == /work && $(id -u) == 0 && ! -e /var/run/docker.sock ]]
[[ -f .resana-opensandbox && ! -L .resana-opensandbox ]]
[[ "$HOME" == /work/* && -d "$HOME" ]]
python -B - <<'PY'
import json
import re
import sys
from pathlib import Path

runtime = json.loads(Path("output/runtime.json").read_text())
assert sys.version_info[:2] == (3, 14) and not sys.flags.optimize
assert runtime["task"] == "career" and runtime["arch"] == "x86_64" and runtime["opensandbox"]
assert re.fullmatch("[a-f0-9-]{36}", Path(".resana-opensandbox").read_text().strip())
for name in ("resana-core", "masir", "jooya", "jaryan"):
    repo = Path("src") / name
    assert repo.is_dir() and not repo.is_symlink() and (repo / "uv.lock").is_file()
    assert not (repo / ".env").exists() and not (repo / ".venv").exists()
PY

export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 TZ=UTC
export UV_PYTHON_DOWNLOADS=never UV_CONCURRENT_BUILDS=1 PYTHONDONTWRITEBYTECODE=1
export PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
printf '%s\n' '{"passed":false,"phase":"packages"}' >output/career.json
(
  umask 022
  apt-get -qq install -y --no-install-recommends postgresql-17 postgresql-client-17 \
    util-linux valkey-server chromium fontconfig fonts-dejavu-core fonts-noto-core \
    libmagic1 libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 libcairo2
)
printf '%s\n' '{"passed":false,"phase":"mailpit"}' >output/career.json
archive=$(mktemp)
trap 'rm -f -- "$archive"' EXIT
curl -fsSL --retry 3 --max-time 120 \
  https://github.com/axllent/mailpit/releases/download/v1.35.1/mailpit-linux-amd64.tar.gz -o "$archive"
echo "f4c0d62fcb32faa9747037990dc7667a255224055c9ed482511448fd85e94e20  $archive" | sha256sum -c -
tar -xzf "$archive" --no-same-owner -C /work mailpit
timeout -k 15s 40m python -B -u job/career/runner.py

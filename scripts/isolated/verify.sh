#!/usr/bin/env bash
# Run inside the sandbox. Do not forward CI credentials or attach host directories.
set -euo pipefail
umask 077
[[ "$PWD" == /work && "$#" == 2 && "$2" =~ ^[a-f0-9-]{36}$ ]]
[[ -z "${GITHUB_TOKEN:-}${GH_TOKEN:-}${GITHUB_ACTIONS:-}" && ! -e /var/run/docker.sock ]]
[[ "$(id -u)" == 0 && "$(uname -m)" == x86_64 ]]
printf '%s\n' "$2" >.resana-opensandbox
python - "$1" <<'PY'
from datetime import datetime, timezone
import json, platform, sys
from pathlib import Path
assert sys.version_info[:2] == (3,14)
receipt = dict(task=sys.argv[1], python=platform.python_version(), arch=platform.machine(),
               opensandbox="1.3.2", started=datetime.now(timezone.utc).isoformat())
Path("output/runtime.json").write_text(json.dumps(receipt, indent=2) + "\n")
print(json.dumps(receipt))
PY
case "$1" in
  runtime) exit 0 ;;
  guides|screens|packages|intake|theme|benchmark|journeys|registry|career|public|hire-nav|shared-nav|talent-nav|hire-panels|shared-panels|team-nav|inference|career-model|applicant-nav|guest-nav)
    export DEBIAN_FRONTEND=noninteractive
    sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources
    echo 'Acquire::Retries "3";' >/etc/apt/apt.conf.d/80retry
    apt-get -qq update
    apt-get -qq install -y --no-install-recommends git curl ca-certificates
    python -m pip install -q --disable-pip-version-check uv==0.13.5
    export UV_PYTHON_DOWNLOADS=never
    ;;
  *) echo "Unknown task" >&2; exit 1 ;;
esac

case "$1" in
  packages)
    install -m 755 job/cosign /usr/local/bin/cosign
    bash job/packages.sh
    ;;
  intake) bash job/intake.sh ;;
  benchmark) bash job/benchmark.sh "$(cat job/sample)" ;;
  theme) bash job/theme.sh ;;
  journeys|registry|inference) bash job/journeys.sh "$1" ;;
  public) bash job/public.sh ;;
  shared-nav) bash job/shared_nav.sh ;;
  hire-nav) bash job/hire-nav/run.sh ;;
  talent-nav) bash job/talent_nav/run.sh ;;
  hire-panels) bash job/hire_panels/run.sh ;;
  shared-panels) bash job/shared_panels/run.sh ;;
  team-nav) bash job/team_nav/run.sh ;;
  applicant-nav) bash job/applicant_nav/run.sh ;;
  guest-nav) bash job/guest_nav/run.sh ;;
  career|career-model)
    directory=$(mktemp -d /work/career.XXXXXXXX)
    trap 'rm -rf -- "$directory"' EXIT
    export HOME="$directory"
    export GOMAXPROCS=2 RAYON_NUM_THREADS=2 NODE_OPTIONS=--max-old-space-size=2800
    if [[ "$1" == career-model ]]; then
      timeout -k 15s 45m python -B -u job/career_model.py
    else
      python -B -u job/career.py
    fi
    ;;
  guides|screens)
    bash job/guides.sh
    if [[ "$1" == screens ]]; then bash job/screens.sh; fi
    ;;
esac

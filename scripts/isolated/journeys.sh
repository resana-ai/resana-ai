#!/usr/bin/env bash
# No secrets, shared services, source mounts or active accounts are used by these tests.
set -euo pipefail
umask 077
suite=${1:-journeys}
[[ "$suite" == journeys || "$suite" == registry || "$suite" == inference ]]
cd /work
[[ -s .resana-opensandbox && ! -e /var/run/docker.sock && $(id -u) == 0 ]]
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 TZ=UTC
export UV_PYTHON_DOWNLOADS=never PYTHONDONTWRITEBYTECODE=1 CI=true NEXT_TELEMETRY_DISABLED=1
export NODE_OPTIONS=--max-old-space-size=2400 GOMAXPROCS=2 RAYON_NUM_THREADS=2
(
  umask 022
  apt-get -qq install -y --no-install-recommends \
    postgresql-17 postgresql-client-17 util-linux fontconfig fonts-dejavu-core libmagic1 \
    libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 libcairo2
)
if [[ "$suite" == inference ]]; then
  (
    umask 022
    apt-get -qq install -y --no-install-recommends libgomp1 libcurl4t64
  )
fi
# Core and Pazir use fresh loopback Valkey instances with no persistence.
if [[ "$suite" == registry || "$suite" == inference ]] || grep -Eq '"resana-core"|"pazir"' job/journeys.json; then
  (
    umask 022
    apt-get -qq install -y --no-install-recommends valkey-server
  )
fi
if [[ "$suite" == registry || "$suite" == inference ]] || grep -q '"resana-core"' job/journeys.json; then
  mailpit=$(mktemp)
  curl -fLsS --retry 3 --max-time 120 \
    https://github.com/axllent/mailpit/releases/download/v1.35.1/mailpit-linux-amd64.tar.gz -o "$mailpit"
  echo "f4c0d62fcb32faa9747037990dc7667a255224055c9ed482511448fd85e94e20  $mailpit" | sha256sum -c -
  tar -xzf "$mailpit" --no-same-owner -C /work mailpit
  rm -f "$mailpit"
fi
if [[ "$suite" == journeys ]] && grep -Eq '"core-dates"|"browser": true' job/journeys.json; then
  (
    umask 022
    apt-get -qq install -y --no-install-recommends chromium fonts-noto-core
  )
  export CORE_TEST_CHROMIUM=/usr/bin/chromium PW_CHROMIUM_PATH=/usr/bin/chromium
fi
work=$(mktemp -d /work/journeys.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
export HOME="$work"
timeout -k 15s 43m python -B -u "job/$suite.py"

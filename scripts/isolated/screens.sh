#!/usr/bin/env bash
# Run after guides.sh in the same disposable OpenSandbox.
set -euo pipefail
umask 077
cd /work
test "$(id -u)" = 0
test -f job/products.json
test -f job/screens.py
test -d guides/resana-core-temp/scripts
mkdir -p output
rm -f output/screens.json output/screens.tar.gz

if [[ ! -x /usr/bin/chromium ]]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get -qq update
  apt-get -qq install -y --no-install-recommends chromium fonts-dejavu-core
fi

# No sign-in or Playwright browser download. Use the public Core lock and
# a fresh browser profile, even when the guide build already ran Chromium.
home="$(mktemp -d)"
trap 'rm -rf -- "$home"' EXIT
export HOME="$home"
guides/resana-core-temp/.venv/bin/python -I -B -u job/screens.py

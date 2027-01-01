#!/usr/bin/env bash
# The trusted runner stages main-only pins, guides.py and the theme check.
set -euo pipefail
umask 077
cd /work
test -s .resana-opensandbox
work=$(mktemp -d /work/theme.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
export HOME="$work" CI=true NO_COLOR=1
export GOMAXPROCS=2 RAYON_NUM_THREADS=2 UV_THREADPOOL_SIZE=2
export NODE_OPTIONS="--max-old-space-size=1536"
timeout -k 15s 43m python -B -u job/theme.py

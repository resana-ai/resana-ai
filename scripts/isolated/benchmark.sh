#!/usr/bin/env bash
# Only the staged public Kadr commit and a freshly generated corpus enter this test.
set -euo pipefail
umask 077
cd /work
[[ $(id -u) == 0 && -s .resana-opensandbox && ! -e /var/run/docker.sock ]]
[[ -z "${GITHUB_TOKEN:-}${GH_TOKEN:-}${OPENROUTER_API_KEY:-}" ]]
[[ $# == 1 && ($1 == development || $1 == holdout || $1 == confirmation) ]]
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 TZ=UTC
export UV_PYTHON_DOWNLOADS=never PYTHONDONTWRITEBYTECODE=1
python job/benchmark.py fetch "$1"
(
  umask 022
  apt-get -qq install -y --no-install-recommends \
    postgresql-17 postgresql-client-17 util-linux tesseract-ocr tesseract-ocr-eng tesseract-ocr-fas \
    poppler-utils fontconfig fonts-noto-core fonts-dejavu-core fonts-liberation2 fonts-freefont-ttf \
    libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 libcairo2
)
python=$(command -v python)
uv sync --project bench/kadr --locked --all-packages --python "$python"
uv venv --python "$python" bench/generator
uv pip install --python bench/generator/bin/python weasyprint==70.0 pillow==13.0.0 python-docx==1.2.0

# The public integration harness migrates separate Kadr and bundled platform databases.
pg=/usr/lib/postgresql/17/bin
dir=$(mktemp -d)
control() { (cd /tmp && runuser -u postgres -- "$pg/pg_ctl" -D "$dir/data" "$@"); }
cleanup() {
  if [[ -e "$dir/data/postmaster.pid" ]]; then control -m fast -w stop; fi
  rm -rf -- "$dir"
}
trap cleanup EXIT
password=$("$python" -c 'import secrets; print(secrets.token_hex(24))')
printf '%s\n' "$password" >"$dir/password"
chown -R postgres "$dir"
(
  cd /tmp
  runuser -u postgres -- "$pg/initdb" -D "$dir/data" --locale=C.UTF-8 \
    --auth-local=peer --auth-host=scram-sha-256 --pwfile="$dir/password" >/dev/null
)
rm "$dir/password"
control -o "-h 127.0.0.1 -p 25479 -k $dir" -l "$dir/log" -w start
env -i PATH="$PATH" HOME=/work/bench LANG=C.UTF-8 TZ=UTC \
  PYTHONDONTWRITEBYTECODE=1 OMP_THREAD_LIMIT=1 OPENBLAS_NUM_THREADS=1 \
  KADR_TEST_PG_ADMIN="postgresql://postgres:$password@127.0.0.1:25479/postgres" \
  bench/kadr/.venv/bin/python job/benchmark.py check "$1"

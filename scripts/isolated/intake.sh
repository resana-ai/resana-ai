#!/usr/bin/env bash
# Run inside the disposable sandbox after verify.sh has prepared Python and apt.
set -euo pipefail
umask 077
cd /work
[[ $(id -u) == 0 && -f .resana-opensandbox && ! -e /var/run/docker.sock ]]
[[ -z "${GITHUB_TOKEN:-}${GH_TOKEN:-}${OPENROUTER_API_KEY:-}" ]]
export DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 TZ=UTC
export UV_PYTHON_DOWNLOADS=never PYTHONDONTWRITEBYTECODE=1
(
  umask 022
  apt-get -qq install -y --no-install-recommends \
    postgresql-17 postgresql-client-17 util-linux \
    tesseract-ocr tesseract-ocr-eng tesseract-ocr-fas fonts-dejavu-core fonts-freefont-ttf \
    fontconfig libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 libcairo2
)

python job/intake.py fetch
cd /work/intake
uv sync --locked --all-packages --python "$(command -v python)"
checked=(
  apps/intake/src/kadr_intake/resume_fields.py apps/intake/tests/test_resume_fields.py
  apps/api/src/kadr_api/services/candidates.py apps/api/tests/integration/test_search.py
)
for file in \
  apps/platform/src/kadr_platform/services/documents.py \
  apps/platform/tests/unit/test_document_{raster,mobiles}.py \
  apps/api/tests/unit/test_identity_contacts.py \
  apps/api/tests/integration/test_identity_evidence.py \
  packages/py-common/src/kadr_common/ocr_scan.py \
  apps/intake/src/kadr_intake/image_{resume,contacts}.py \
  apps/intake/src/kadr_intake/{handler,ocr,work_block,printed_years,printed_job,printed_rows}.py \
  apps/api/src/kadr_api/api/internal.py \
  apps/intake/tests/test_{work_forms,work_block,printed_job,printed_years,scan_reading,scan_period,scan_identity}.py; do
  if [[ -f "$file" ]]; then checked+=("$file"); fi
done
.venv/bin/python scripts/check_no_comments.py
.venv/bin/ruff check "${checked[@]}"
.venv/bin/ruff format --check "${checked[@]}"
.venv/bin/mypy -p kadr_intake -p kadr_api -p kadr_platform -p kadr_common

# The integration fixture provisions its own databases and application roles.
# A fresh loopback cluster replaces the test suite's Docker fallback.
pg=/usr/lib/postgresql/17/bin
dir=$(mktemp -d)
control() { (cd /tmp && runuser -u postgres -- "$pg/pg_ctl" -D "$dir/data" "$@"); }
cleanup() {
  if [[ -e "$dir/data/postmaster.pid" ]]; then control -m fast -w stop; fi
  rm -rf -- "$dir"
}
trap cleanup EXIT
password=$(python -c 'import secrets; print(secrets.token_hex(24))')
printf '%s\n' "$password" >"$dir/password"
chown -R postgres "$dir"
(
  cd /tmp
  runuser -u postgres -- "$pg/initdb" -D "$dir/data" --locale=C.UTF-8 \
    --auth-local=peer --auth-host=scram-sha-256 --pwfile="$dir/password" >/dev/null
)
rm "$dir/password"
control -o "-h 127.0.0.1 -p 25478 -k $dir" -l "$dir/log" -w start
KADR_TEST_PG_ADMIN="postgresql://postgres:$password@127.0.0.1:25478/postgres" \
  .venv/bin/python /work/job/intake.py check

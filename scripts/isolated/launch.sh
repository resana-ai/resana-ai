#!/usr/bin/env bash
# This runner hosts OpenSandbox. Only the sandbox receives the public work bundle.
set -euo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_KIND:-}" == github-hosted ]]
[[ "${TASK:-}" =~ ^(runtime|packages|guides|screens|intake|theme|benchmark|journeys|registry|career|public|hire-nav|shared-nav|talent-nav|hire-panels|shared-panels|team-nav|inference|career-model|applicant-nav|guest-nav)$ ]]
root=${RUNNER_TEMP:?}
server=$root/server/bin/opensandbox-server
client=$root/client/bin/osb
image=python:3.14-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
export SANDBOX_CONFIG_PATH="$root/server.toml"
"$server" init-config "$SANDBOX_CONFIG_PATH" --example docker
sed -i -E 's/^# publish_host = .*/publish_host = "127.0.0.1"/' "$SANDBOX_CONFIG_PATH"
python - <<'PY'
import os
import tomllib
from pathlib import Path
cfg = tomllib.loads(Path(os.environ["SANDBOX_CONFIG_PATH"]).read_text())
assert cfg["server"]["host"] == cfg["docker"]["publish_host"] == "127.0.0.1"
assert cfg["runtime"]["type"] == "docker" and not cfg["storage"]["allowed_host_paths"]
PY
key=$(openssl rand -hex 32)
printf '[connection]\ndomain = "127.0.0.1:8080"\nprotocol = "http"\napi_key = "%s"\n' "$key" >"$root/client.toml"
OPENSANDBOX_SERVER_API_KEY="$key" "$server" >"$root/service.log" 2>&1 &
pid=$!
unset key
sandbox=
osb() { "$client" --config "$root/client.toml" --request-timeout 180 "$@"; }
cleanup() {
  if [[ -n "$sandbox" ]]; then osb sandbox kill "$sandbox" >/dev/null || true; fi
  kill "$pid" 2>/dev/null || true
  wait "$pid" 2>/dev/null || true
  rm -f "$root/client.toml" "$root/service.log" "$SANDBOX_CONFIG_PATH" "$root/input.tgz"
}
trap cleanup EXIT
for i in $(seq 1 60); do
  if curl --max-time 2 --silent --fail http://127.0.0.1:8080/health >/dev/null; then break; fi
  if ! kill -0 "$pid" 2>/dev/null; then echo "OpenSandbox server failed to start" >&2; exit 1; fi
  sleep 1
done
curl --max-time 5 -fsS http://127.0.0.1:8080/health
echo
docker pull --quiet "$image"
sandbox=$(osb sandbox create --image "$image" --timeout 60m --ready-timeout 4m \
  --resource cpu=3 --resource memory=7Gi -m project=resana -m task="$TASK" -o json | jq -er '.id')
[[ "$sandbox" =~ ^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$ ]]
echo "OpenSandbox $sandbox ready"
tar -C "$root/payload" -czf "$root/input.tgz" .
osb file upload "$sandbox" "$root/input.tgz" /tmp/input.tgz
osb command run -t 50m -o raw "$sandbox" --argv -- bash -eu -c '
  umask 077
  mkdir -p /work/output
  cd /work
  tar -xzf /tmp/input.tgz --no-same-owner
  rm /tmp/input.tgz
  status=0
  bash job/verify.sh "$1" "$2" || status=$?
  echo "$status" >/tmp/status
  if [[ "$status" == 0 ]]; then
    tar -C output -cf /tmp/result.tar .
  else
    mkdir /tmp/failed
    cp /tmp/status /tmp/failed/status
    for report in output/runtime.json output/"$1".json; do
      if [[ -f "$report" && ! -L "$report" ]]; then cp "$report" /tmp/failed/; fi
    done
    if [[ "$1" == theme && -f output/theme.json && -f output/theme.tar.gz && ! -L output/theme.tar.gz ]]; then
      cp output/theme.tar.gz /tmp/failed/
    fi
    if [[ "$1" == journeys && -f output/formatted.tar && ! -L output/formatted.tar ]]; then
      cp output/formatted.tar /tmp/failed/
    fi
    tar -C /tmp/failed -cf /tmp/result.tar .
  fi
  cd /tmp
  sha256sum result.tar > manifest
  split -b 25M -a 3 -d result.tar result-part-
  ls -1 result-part-* >> manifest
' -- "$TASK" "$sandbox"
osb file download "$sandbox" /tmp/manifest "$root/manifest"
cd "$root"
[[ $(wc -l <manifest) -lt 82 ]]
while read -r part; do
  [[ "$part" =~ ^result-part-[0-9]{3}$ ]]
  osb file download "$sandbox" "/tmp/$part" "$root/$part"
  cat "$part" >>result.tar
  rm "$part"
done < <(tail -n +2 manifest)
read -r digest filename <manifest
[[ "$digest" =~ ^[0-9a-f]{64}$ && "$filename" == result.tar ]]
printf '%s  result.tar\n' "$digest" | sha256sum --check
osb file download "$sandbox" /tmp/status "$root/status"
if [[ "$(cat "$root/status")" != 0 ]]; then
  mv "$root/result.tar" "$root/incomplete.tar"
  echo "OpenSandbox did not complete the $TASK checks" >&2
  exit 1
fi
tar -tf "$root/result.tar" | grep -Fx ./runtime.json
sha256sum "$root/result.tar"

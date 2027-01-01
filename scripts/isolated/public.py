"""Exercise public production builds against real Next servers inside OpenSandbox."""

from contextlib import contextmanager
from functools import cache
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess as sp
import tempfile
import time

from playwright.sync_api import sync_playwright

import guides
import theme
from public_pages import exercise

WEB = {"masir": "masir-web", "jaryan": "services/jaryan-web", "fori": "apps/manager"}
HOST = "127.0.0.1"
OUT = guides.OUT / "public.json"


def write(data):
    temp = OUT.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    temp.replace(OUT)


def run(root, *args):
    # Keep command output, including application configuration, off the public log.
    sp.run(args, cwd=root, check=True, stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=480)


@cache
def pnpm(version):
    return theme.npm("pnpm", version) / theme.PNPM[version]


def build(src, repo, row):
    relative = WEB.get(repo, "apps/web")
    project = src / relative
    assert project.resolve() == project
    for prefix in (src, project):
        if any((prefix / name).exists() for name in (
            ".env", ".env.local", ".env.production", ".env.production.local",
        )):
            raise ValueError("Unexpected environment settings")
    row["step"] = "install"
    info = json.loads((project / "package.json").read_bytes())
    pkg = info["name"]
    assert re.fullmatch(r"(?:@[a-z0-9-]+/)?[a-z][a-z0-9-]*", pkg)
    version = json.loads((src / "package.json").read_bytes()).get("packageManager", "pnpm@12.14.0")
    manager = pnpm(version.removeprefix("pnpm@"))
    run(src, "node", manager, "--filter", pkg + "...", "install",
        "--frozen-lockfile", "--ignore-scripts", "--prefer-offline")
    row["step"] = "assets"
    if info["scripts"].get("prebuild"):
        run(project, "node", manager, "run", "prebuild")
    row["step"] = "build"
    run(project, "node", "node_modules/next/dist/bin/next", "build", "--webpack")
    standalone = project / ".next/standalone" / relative
    if not (standalone / "server.js").is_file():
        raise FileNotFoundError
    for path in ("public", ".next/static"):
        shutil.copytree(project / path, standalone / path, dirs_exist_ok=True)
    return standalone


@contextmanager
def server(root, host=HOST, *, bind=None, launcher=None):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    origin = f"http://{host}:{port}"
    api = "http://127.0.0.1:25633"
    issuer = "http://127.0.0.1:25634"
    env = {
        "NODE_ENV": "production", "ENVIRONMENT": "test", "HOSTNAME": bind or host, "PORT": str(port),
        "PATH": os.environ["PATH"], "HOME": os.environ["HOME"], "TZ": "UTC",
        "NEXT_TELEMETRY_DISABLED": "1", "APP_URL": origin, "OIDC_ISSUER": issuer,
        "API_INTERNAL_URL": api, "PUBLIC_API_URL": api, "SESSION_SECRET": secrets.token_hex(32),
        "KADR_API_INTERNAL_URL": api, "PLATFORM_INTERNAL_URL": issuer, "NIROO_WEB_PUBLIC_URL": origin,
        "NIROO_WEB_API_INTERNAL_URL": api, "NIROO_WEB_IDENTITY_INTERNAL_URL": issuer,
        "NIROO_WEB_IDENTITY_PUBLIC_URL": issuer, "NIROO_WEB_SESSION_SECRET": secrets.token_hex(32),
    }
    args = ["node", launcher] if launcher else ["node", "--dns-result-order=ipv4first", "server.js"]
    with sp.Popen(args, cwd=root, env=env, stdout=sp.DEVNULL,
                  stderr=sp.DEVNULL) as child:
        try:
            for _ in range(200):
                if child.poll() is not None:
                    raise ChildProcessError
                try:
                    with socket.create_connection((host, port), timeout=1):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise TimeoutError
            yield origin
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=6)
                except sp.TimeoutExpired:
                    child.kill()


def main():
    assert Path.cwd() == Path("/work") and (Path("/work/.resana-opensandbox")).is_file()
    assert json.loads((guides.OUT / "runtime.json").read_bytes())["task"] == "public"
    revisions = json.loads((guides.JOB / "revisions.json").read_bytes())
    assert 1 <= len(revisions) <= 5
    guides.ROOT.mkdir()
    os.environ["PATH"] = str(theme.npm("node-linux-x64", theme.NODE)) + ":" + os.environ["PATH"]
    data = {"passed": False, "apps": {}, "revisions": revisions}
    write(data)
    with sync_playwright() as pw:
        for repo, revision in revisions.items():
            start = time.monotonic()
            row = data["apps"][repo] = {"passed": False, "step": "fetch"}
            try:
                with tempfile.TemporaryDirectory(dir=guides.ROOT) as directory:
                    source = Path(directory) / repo
                    guides.fetch(repo, revision, source)
                    root = build(source, repo, row)
                    row["step"] = "serve"
                    if repo in {"kadr", "ahanroba"}:
                        from urllib.parse import urlsplit
                        from public_pages import landing_routes
                        comparison = row["numeric_bind"] = {}
                        with server(root) as numeric_origin:
                            landing_routes(urlsplit(numeric_origin), repo, comparison)
                        local = row["named_bind"] = {}
                        entry = source / "scripts/preview-web.mjs"
                        launcher = entry if entry.is_file() else None
                        if launcher:
                            for path in ("public", ".next/static"):
                                shutil.rmtree(root / path)
                            local["preview"] = True
                        with server(root, "localhost", launcher=launcher) as named_origin:
                            landing_routes(urlsplit(named_origin), repo, local)
                            for sample in local["landing_routes"]:
                                if sample["path"].startswith("/en/"):
                                    assert sample["status"] in (307, 308)
                                    assert sample["to"] == sample["path"][3:]
                                else:
                                    assert sample["status"] == 200
                    # Match the Dockerfile inside the isolated container. All client
                    # requests still use loopback and the random port is unpublished.
                    with server(root, bind="0.0.0.0") as origin:
                        row["step"] = "browser"
                        browser = pw.chromium.launch(executable_path="/usr/bin/chromium")
                        try:
                            data["chromium"] = browser.version
                            exercise(browser, origin, repo, row)
                            assert len(row["public_pages"]) == 4
                        finally:
                            browser.close()
                    if repo == "niroo":
                        row["step"] = "ui_manifest"
                        ui = source / "packages/ui"
                        manifest = ui / "VENDOR.json"
                        prior = json.loads(manifest.read_bytes())
                        # Calculate the proposed digest only after all rendered checks have passed.
                        # All writes stay in this disposable checkout. Publishing needs separate review.
                        target = theme.vendor(ui, update=True)
                        assert {**prior, "sha256": target["sha256"]} == target
                        row.update(recorded_digest=prior["sha256"], rendered_digest=target["sha256"],
                                   manifest_current=target == prior)
                row.update(step="complete", passed=True)
            except Exception as exc:
                row["error"] = type(exc).__name__
                if isinstance(exc, sp.CalledProcessError):
                    row["exit"] = exc.returncode
            row["seconds"] = round(time.monotonic() - start, 3)
            print(repo, row["step"], row["passed"], row["seconds"], flush=True)
            write(data)
    data["passed"] = all(row["passed"] for row in data["apps"].values())
    write(data)
    if not data["passed"]:
        raise SystemExit("One or more public sites need attention")


if __name__ == "__main__":
    main()

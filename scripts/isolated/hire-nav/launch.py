"""Fetch two pinned public sources and reuse the isolated career service lifecycle."""

from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess as sp
import sys
from time import monotonic

import receipt

JOB = Path("/work/job")
HERE = JOB / "hire-nav"
LIGHTHOUSE = (HERE / "lighthouse").is_file()
sys.path[:0] = [str(JOB), str(JOB / "career")]
import guides
import theme
from runner import CORE, SOURCE, invoke, services, sync


def prepare():
    revisions = json.loads((JOB / "revisions.json").read_bytes())
    assert set(revisions) == {"resana-core", "niroo"}
    assert all(re.fullmatch("[0-9a-f]{40}", sha) for sha in revisions.values())
    receipt.update(revisions=revisions)
    guides.ROOT.mkdir()
    SOURCE.mkdir()
    for code in ("resana-core", "niroo"):
        repo = SOURCE / code
        guides.fetch(code, revisions[code], repo)
        assert (repo / "uv.lock").is_file()
        assert not any((repo / name).exists() for name in (".env", ".venv"))
    repo = SOURCE / "niroo"
    app = repo / "apps/web"
    for root in (app, repo / "apps/api"):
        assert not any((root / name).exists() for name in (
            ".env", ".env.local", ".env.production", ".env.production.local",
        ))
    receipt.update(phase="core-python")
    sync(CORE)
    receipt.update(phase="product-python")
    invoke("uv", "sync", "--python", "3.14", "--locked", "--no-dev", "--package",
           "niroo-api", directory=repo)
    receipt.update(phase="install")
    manager = json.loads((repo / "package.json").read_bytes())["packageManager"]
    assert manager.startswith("pnpm@")
    version = manager.split("@", 1)[1]
    assert version in theme.PNPM
    os.environ["PATH"] = str(theme.npm("node-linux-x64", theme.NODE)) + ":" + os.environ["PATH"]
    pnpm = theme.npm("pnpm", version) / theme.PNPM[version]
    invoke("node", pnpm, "--filter", "web...", "install", "--frozen-lockfile",
           "--ignore-scripts", directory=repo)
    receipt.update(phase="fonts", manager=manager, node=theme.NODE)
    invoke("node", "scripts/fonts.mjs", directory=app)
    if LIGHTHOUSE:
        from web_budget import install
        install(pnpm, invoke)
    receipt.update(phase="build", bundler="turbopack" if LIGHTHOUSE else "webpack")
    flags = () if LIGHTHOUSE else ("--webpack",)
    invoke("node", "node_modules/next/dist/bin/next", "build", *flags, directory=app)
    standalone = app / ".next/standalone/apps/web"
    assert (standalone / "server.js").is_file()
    for part in ("public", ".next/static"):
        shutil.copytree(app / part, standalone / part, dirs_exist_ok=True)


def complete():
    if not receipt.complete():
        return False
    if not LIGHTHOUSE:
        return True
    from web_budget import complete as measured
    return measured(receipt.read())


def exercise(urls):
    env = {
        **{key: os.environ[key] for key in ("PATH", "HOME", "LANG", "TZ")},
        **urls,
        "PYTHONPATH": os.pathsep.join((str(HERE), str(CORE / "tests/integration"))),
        "PYTHONDONTWRITEBYTECODE": "1",
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "HTTP_PROXY": "http://127.0.0.1:1",
        "HTTPS_PROXY": "http://127.0.0.1:1",
        "CORE_ENV": "test",
        "CORE_AI_CATALOG_REFRESH_HOURS": "0",
    }
    receipt.update(phase="collection")
    target = CORE / "tests/integration/test_hire_navigation.py"
    with target.open("x") as output:
        output.write((HERE / "exercise.py").read_text())
    try:
        with sp.Popen(
            [".venv/bin/python", "-m", "pytest", "-q", "--tb=short", "--show-capture=no",
             "--assert=plain", "-p", "no:cacheprovider", str(target.relative_to(CORE))],
            env=env, cwd=CORE, start_new_session=True, stdout=sp.PIPE, stderr=sp.STDOUT,
        ) as child:
            try:
                raw = child.communicate(timeout=1200 if LIGHTHOUSE else 480)[0].decode(errors="replace")
            except sp.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.communicate()
                raise
    finally:
        target.unlink()
    clean = bool(re.search(r"^live model requests: 0\s*$", raw, re.M))
    receipt.update(zero_model_requests_confirmed=clean)
    if child.returncode or "1 passed" not in raw or not complete():
        locations = re.findall(
            r"\b(?:test_hire_navigation|hire_views|web_budget|receipt|conftest|harness)[.]py:[0-9]+\b",
            raw,
        )
        receipt.update(locations=locations[-6:])
        raise RuntimeError("incomplete")


def main():
    assert Path.cwd() == Path("/work") and Path(__file__).resolve().parent == HERE
    assert Path("/work/.resana-opensandbox").is_file() and not Path("/var/run/docker.sock").exists()
    assert json.loads(Path("/work/output/runtime.json").read_bytes())["task"] == "hire-nav"
    assert sys.version_info[:2] == (3, 14) and not sys.flags.optimize
    started = monotonic()
    receipt.write({"product": "niroo", "passed": False, "phase": "source",
                   "measure_public": LIGHTHOUSE, "views": {}})
    try:
        prepare()
        receipt.update(phase="services")
        with services("niroo") as urls:
            exercise(urls)
            receipt.update(phase="cleanup")
        receipt.update(phase="complete", passed=complete())
    except Exception as exc:
        if "failure" not in receipt.read():
            receipt.update(failure="timeout" if isinstance(exc, (TimeoutError, sp.TimeoutExpired))
                           else "incomplete")
    finally:
        receipt.update(seconds=round(monotonic() - started, 2), finished=datetime.now(UTC).isoformat())
    result = receipt.read()
    print("Niroo signed navigation", result["phase"], flush=True)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

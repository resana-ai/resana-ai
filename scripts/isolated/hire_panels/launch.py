"""Prepare the pinned public builds. Run and tear down each full stack separately."""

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
HERE = JOB / "hire_panels"
sys.path[:0] = [str(JOB), str(JOB / "career")]
import guides
import theme
from product_build import node_tools
from runner import CORE, SOURCE, invoke, services, sync

SUITE = "tests/integration/test_hire_panels.py"


def prepare():
    assert Path.cwd() == Path("/work") and Path(__file__).resolve().parent == HERE
    assert Path(".resana-opensandbox").is_file() and not Path("/var/run/docker.sock").exists()
    assert json.loads((guides.OUT / "runtime.json").read_bytes())["task"] == "hire-panels"
    pins = json.loads((JOB / "revisions.json").read_bytes())
    assert set(pins) == {"resana-core", *receipt.PRODUCTS}
    assert all(re.fullmatch("[a-f0-9]{40}", sha) for sha in pins.values())
    report = {
        "passed": False, "phase": "sources", "revisions": pins,
        "products": {slug: {"phase": "queued", "passed": False, "views": {}}
                     for slug in receipt.PRODUCTS},
    }
    receipt.save(report)
    guides.ROOT.mkdir()
    SOURCE.mkdir()
    for slug, pin in pins.items():
        repo = SOURCE / slug
        guides.fetch(slug, pin, repo)
        assert (repo / "uv.lock").is_file()
        for root in (repo, repo / "apps/api", repo / "apps/web"):
            assert not any((root / name).exists() for name in (
                ".env", ".env.local", ".env.production", ".env.production.local", ".venv",
            ))
    report["phase"] = "tools"
    receipt.save(report)
    sync(CORE)
    managers = {"12.14.0": node_tools()}
    report.update(phase="products", node=theme.NODE)
    receipt.save(report)
    return managers


def build(slug, managers):
    repo = SOURCE / slug
    app = repo / "apps/web"
    version = json.loads((repo / "package.json").read_bytes())["packageManager"].removeprefix("pnpm@")
    assert version in theme.PNPM
    receipt.update(slug, "sync", pnpm=version)
    invoke("uv", "sync", "--locked", "--python", "3.14", "--package", receipt.CODE[slug] + "-api",
           "--no-dev", directory=repo)
    receipt.update(slug, "install")
    if version not in managers:
        managers[version] = theme.npm("pnpm", version) / theme.PNPM[version]
    name = json.loads((app / "package.json").read_bytes())["name"]
    assert name == ("@kadr/web" if slug == "kadr" else "web")
    invoke("node", managers[version], "--filter", name + "...", "install", "--frozen-lockfile",
           "--ignore-scripts", "--prefer-offline", directory=repo)
    if slug == "pazir":
        receipt.update(slug, "assets")
        invoke("node", "scripts/brand-assets.mjs", directory=app)
    receipt.update(slug, "build")
    invoke("node", "node_modules/next/dist/bin/next", "build", "--webpack", directory=app)
    server = app / ".next/standalone/apps/web"
    assert (server / "server.js").is_file()
    if slug in {"kadr", "ahanroba"}:
        # The product preview copies its own assets before starting Next.
        assert (repo / "scripts/preview-web.mjs").is_file()
    else:
        for path in ("public", ".next/static"):
            shutil.copytree(app / path, server / path, dirs_exist_ok=True)


def exercise(slug, urls):
    env = {
        **{key: os.environ[key] for key in ("PATH", "HOME", "LANG", "TZ")},
        **urls,
        "PYTHONPATH": os.pathsep.join((str(HERE), str(CORE / "tests/integration"))),
        "PYTHONDONTWRITEBYTECODE": "1", "HIRE_PANEL": slug,
        "CORE_ENV": "test", "CORE_AI_CATALOG_REFRESH_HOURS": "0",
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "HTTP_PROXY": "http://127.0.0.1:1", "HTTPS_PROXY": "http://127.0.0.1:1",
    }
    receipt.update(slug, "collection")
    with sp.Popen(
        [".venv/bin/python", "-m", "pytest", "-q", "--tb=short", "--show-capture=no",
         "--assert=plain", "-p", "no:cacheprovider", SUITE],
        cwd=CORE, env=env, start_new_session=True, stdout=sp.PIPE, stderr=sp.STDOUT,
    ) as child:
        try:
            raw = child.communicate(timeout=420)[0].decode(errors="replace")
        except sp.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.communicate()
            raise
    row = receipt.read()["products"][slug]
    zero = bool(re.search(r"^live model requests: 0\s*$", raw, re.M))
    passed = child.returncode == 0 and "1 passed" in raw and zero and receipt.complete(slug, row)
    extra = {} if passed else {"locations": re.findall(
        r"\b(?:test_hire_panels|panel_views|receipt|harness|conftest)[.]py:[0-9]+\b", raw,
    )[-6:]}
    receipt.update(slug, row["phase"], zero_model_requests_confirmed=zero, **extra)
    return passed


def main():
    start = monotonic()
    managers = prepare()
    test = CORE / SUITE
    with test.open("xb") as file:
        file.write((HERE / "exercise.py").read_bytes())
    try:
        for slug in receipt.PRODUCTS:
            began = monotonic()
            try:
                build(slug, managers)
                receipt.update(slug, "database")
                with services(slug) as urls:
                    passed = exercise(slug, urls)
                if passed:
                    receipt.update(slug, "complete", passed=True)
            except Exception as exc:
                phase = receipt.read()["products"][slug]["phase"]
                err = "timeout" if isinstance(exc, (sp.TimeoutExpired, TimeoutError)) else "setup-or-process"
                receipt.update(slug, phase, error=err)
            phase = receipt.read()["products"][slug]["phase"]
            receipt.update(slug, phase, seconds=round(monotonic() - began, 2))
            print(slug, phase, flush=True)
    finally:
        test.unlink()
    report = receipt.read()
    passed = all(row["passed"] for row in report["products"].values())
    report.update(passed=passed, phase="complete" if passed else "incomplete",
                  seconds=round(monotonic() - start, 2), finished=datetime.now(UTC).isoformat())
    receipt.save(report)
    return 0 if passed else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit("Hire panel checks stopped, see hire-panels.json") from None

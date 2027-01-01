"""Build serially and run a separate Core integration test per signed-in product."""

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
HERE = JOB / "shared_panels"
sys.path[:0] = [str(JOB), str(JOB / "career")]
import guides
import theme
from product_build import node_tools
from runner import CORE, SOURCE, invoke, services, sync

SUITE = "tests/integration/test_shared_panels.py"


def prepare():
    assert Path.cwd() == Path("/work") and Path(__file__).resolve().parent == HERE
    assert Path(".resana-opensandbox").is_file()
    assert json.loads((guides.OUT / "runtime.json").read_bytes())["task"] == "shared-panels"
    pins = json.loads((JOB / "revisions.json").read_bytes())
    assert set(pins) == {"resana-core", *receipt.PRODUCTS}
    assert all(re.fullmatch("[0-9a-f]{40}", sha) for sha in pins.values())
    report = {
        "passed": False, "phase": "sources", "revisions": pins,
        "products": {name: {"phase": "queued", "passed": False, "views": {}} for name in receipt.PRODUCTS},
    }
    receipt.save(report)
    guides.ROOT.mkdir()
    SOURCE.mkdir()
    for slug, revision in pins.items():
        repo = SOURCE / slug
        guides.fetch(slug, revision, repo)
        assert (repo / "uv.lock").is_file()
        for path in (repo, repo / "apps/web", repo / "apps/api"):
            assert not any((path / name).exists() for name in (
                ".env", ".env.local", ".env.production", ".env.production.local", ".venv",
            ))
    report["phase"] = "tools"
    receipt.save(report)
    sync(CORE)
    manager = node_tools()
    report["phase"] = "products"
    receipt.save(report)
    return manager


def build(product, manager):
    repo = SOURCE / product
    app = repo / "apps/web"
    version, selector = ("10.28.0", "sohbat-web...") if product == "sohbat" else ("12.14.0", "web...")
    assert json.loads((repo / "package.json").read_bytes())["packageManager"] == "pnpm@" + version
    if product == "sohbat":
        manager = theme.npm("pnpm", version) / theme.PNPM[version]
    receipt.update(product, "sync")
    # Tavan seeds its bundled library after migrating both API and grader schemas.
    # No extra workers, players, recording, assessment runners or sandboxes are started.
    packages = ("--all-packages",) if product == "tavan" else ("--package", product + "-api")
    invoke("uv", "sync", "--locked", "--python", "3.14", *packages, "--no-dev", directory=repo)
    receipt.update(product, "install")
    invoke("node", manager, "--filter", selector, "install", "--frozen-lockfile",
           "--ignore-scripts", "--prefer-offline", directory=repo)
    if product == "tavan":
        receipt.update(product, "message-check")
        invoke("node", "scripts/messages.mjs", "--check", directory=app)
    receipt.update(product, "brand-assets")
    invoke("node", "scripts/brand-assets.mjs", directory=app)
    receipt.update(product, "build")
    invoke("node", "node_modules/next/dist/bin/next", "build", "--webpack", directory=app)
    server = app / ".next/standalone/apps/web"
    assert (server / "server.js").is_file()
    for directory in ("public", ".next/static"):
        shutil.copytree(app / directory, server / directory, dirs_exist_ok=True)


def exercise(product, urls):
    env = {
        **{key: os.environ[key] for key in ("PATH", "HOME", "LANG", "TZ")},
        **urls,
        "PYTHONPATH": os.pathsep.join((str(HERE), str(CORE / "tests/integration"))),
        "PYTHONDONTWRITEBYTECODE": "1", "SHARED_PANEL_PRODUCT": product,
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "HTTP_PROXY": "http://127.0.0.1:1", "HTTPS_PROXY": "http://127.0.0.1:1",
        "CORE_ENV": "test", "CORE_AI_CATALOG_REFRESH_HOURS": "0",
    }
    receipt.update(product, "collection")
    with sp.Popen(
        [".venv/bin/python", "-m", "pytest", "-q", "--tb=short", "--show-capture=no",
         "--assert=plain", "-p", "no:cacheprovider", SUITE],
        cwd=CORE, env=env, start_new_session=True, stdout=sp.PIPE, stderr=sp.STDOUT,
    ) as child:
        try:
            raw = child.communicate(timeout=560)[0].decode(errors="replace")
        except sp.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.communicate()
            raise
    row = json.loads(receipt.OUT.read_bytes())["products"][product]
    zero = bool(re.search(r"^live model requests: 0\s*$", raw, re.M))
    passed = child.returncode == 0 and "1 passed" in raw and zero and receipt.complete(product, row)
    extra = {} if passed else {"locations": re.findall(
        r"\b(?:test_shared_panels|panel_views|receipt|harness|conftest)[.]py:[0-9]+\b", raw,
    )[-4:]}
    receipt.update(product, row["phase"], zero_model_requests_confirmed=zero, **extra)
    return passed


def main():
    start = monotonic()
    manager = prepare()
    test = CORE / SUITE
    with test.open("xb") as file:
        file.write((HERE / "exercise.py").read_bytes())
    try:
        for product in receipt.PRODUCTS:
            try:
                build(product, manager)
                receipt.update(product, "database")
                with services(product) as urls:
                    passed = exercise(product, urls)
                if passed:
                    receipt.update(product, "complete", passed=True)
            except Exception as exc:
                row = json.loads(receipt.OUT.read_bytes())["products"][product]
                reason = "timeout" if isinstance(exc, (sp.TimeoutExpired, TimeoutError)) else "setup-or-process"
                extra = {"exit_code": exc.returncode} if isinstance(exc, sp.CalledProcessError) else {}
                receipt.update(product, row["phase"], error=reason, **extra)
            row = json.loads(receipt.OUT.read_bytes())["products"][product]
            print(product, row["phase"], flush=True)
    finally:
        test.unlink()
    report = json.loads(receipt.OUT.read_bytes())
    passed = all(item["passed"] for item in report["products"].values())
    report.update(passed=passed, phase="complete" if passed else "incomplete",
                  seconds=round(monotonic() - start, 2), finished=datetime.now(UTC).isoformat())
    receipt.save(report)
    return 0 if passed else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit("Shared panels stopped, see shared-panels.json") from None

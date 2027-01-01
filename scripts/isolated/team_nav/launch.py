"""Run both signed-in suites, then the independent signed-out Fori Apply journey."""

from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess as sp
import sys
from time import monotonic

import receipt

JOB = Path("/work/job")
HERE = JOB / "team_nav"
sys.path[:0] = [str(JOB), str(JOB / "career")]
import guides
from product_build import node_tools
from runner import CORE, SOURCE, invoke, services, sync

SUITE = "tests/integration/test_team_navigation.py"


def prepare():
    assert Path.cwd() == Path("/work") and Path(__file__).resolve().parent == HERE
    assert Path(".resana-opensandbox").is_file()
    assert json.loads((guides.OUT / "runtime.json").read_bytes())["task"] == "team-nav"
    pins = json.loads((JOB / "revisions.json").read_bytes())
    assert set(pins) == {"resana-core", *receipt.PRODUCTS}
    assert all(re.fullmatch("[0-9a-f]{40}", sha) for sha in pins.values())
    report = {
        "passed": False, "phase": "sources", "revisions": pins,
        "products": {name: {"phase": "queued", "passed": False, "views": {}} for name in receipt.PRODUCTS},
        "apply": {"phase": "queued", "passed": False, "views": {}},
    }
    receipt.save(report)
    guides.ROOT.mkdir()
    SOURCE.mkdir()
    for slug, revision in pins.items():
        repo = SOURCE / slug
        guides.fetch(slug, revision, repo)
        assert (repo / "uv.lock").is_file()
        for path in (repo, repo / "apps/manager", repo / "apps/web", repo / "apps/api", repo / "apps/apply"):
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


def web(repo, name, manager, mark):
    app = repo / "apps" / name
    mark("install")
    invoke("node", manager, "--filter", name + "...", "install", "--frozen-lockfile",
           "--ignore-scripts", "--prefer-offline", directory=repo)
    mark("assets")
    invoke("node", "scripts/brand-assets.mjs", directory=app)
    if name == "apply":
        invoke("node", "scripts/mobile-assets.mjs", directory=app)
    mark("build")
    invoke("node", "node_modules/next/dist/bin/next", "build", "--webpack", directory=app)
    server = app / ".next/standalone/apps" / name
    assert (server / "server.js").is_file()
    for directory in ("public", ".next/static"):
        shutil.copytree(app / directory, server / directory, dirs_exist_ok=True)


def build(product, manager):
    repo = SOURCE / product
    assert json.loads((repo / "package.json").read_bytes()).get("packageManager", "pnpm@12.14.0") == "pnpm@12.14.0"
    receipt.update(product, "sync")
    invoke("uv", "sync", "--locked", "--python", "3.14", "--package", product + "-api",
           "--no-dev", directory=repo)
    web(repo, receipt.APP[product], manager, lambda phase: receipt.update(product, phase))


def run_tests(repo, suite, env, timeout):
    with sp.Popen(
        [".venv/bin/python", "-m", "pytest", "-q", "--tb=short", "--show-capture=no",
         "--assert=plain", "-p", "no:cacheprovider", suite],
        cwd=repo, env=env, start_new_session=True, stdout=sp.PIPE, stderr=sp.STDOUT,
    ) as child:
        try:
            raw = child.communicate(timeout=timeout)[0].decode(errors="replace")
        except sp.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            child.communicate()
            raise
    return child.returncode, raw


def exercise(product, urls):
    env = {
        **{key: os.environ[key] for key in ("PATH", "HOME", "LANG", "TZ")},
        **urls,
        "PYTHONPATH": os.pathsep.join((str(HERE), str(CORE / "tests/integration"))),
        "PYTHONDONTWRITEBYTECODE": "1", "TEAM_NAV_PRODUCT": product,
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "HTTP_PROXY": "http://127.0.0.1:1", "HTTPS_PROXY": "http://127.0.0.1:1",
        "CORE_ENV": "test", "CORE_AI_CATALOG_REFRESH_HOURS": "0",
    }
    receipt.update(product, "collection")
    code, raw = run_tests(CORE, SUITE, env, 420)
    row = json.loads(receipt.OUT.read_bytes())["products"][product]
    zero = bool(re.search(r"^live model requests: 0\s*$", raw, re.M))
    passed = code == 0 and "1 passed" in raw and zero and receipt.complete(product, row)
    extra = {} if passed else {"locations": re.findall(
        r"\b(?:test_team_navigation|team_views|receipt|harness|conftest)[.]py:[0-9]+\b", raw,
    )[-4:]}
    receipt.update(product, row["phase"], zero_model_requests_confirmed=zero, **extra)
    return passed


def apply_phase(phase, **fields):
    report = json.loads(receipt.OUT.read_bytes())
    report["apply"].update(phase=phase, **fields)
    receipt.save(report)


def signed_out(manager):
    repo = SOURCE / "fori"
    apply_phase("sync")
    invoke("uv", "sync", "--locked", "--python", "3.14", "--all-packages", directory=repo)
    web(repo, "apply", manager, apply_phase)
    suite = "apps/api/tests/local/test_team_apply.py"
    created = []
    try:
        for dest, source in ((suite, "apply_fixture.py"), ("apps/apply/e2e/team-apply.mjs", "apply_views.mjs")):
            with (repo / dest).open("xb") as stream:
                created.append(repo / dest)
                stream.write((HERE / source).read_bytes())
        apply_phase("database")
        with services("fori") as urls:
            admin = urls["CORE_TEST_POSTGRES"].replace("postgresql+asyncpg:", "postgresql:")
            assert admin.endswith("@127.0.0.1:25580/career_core")
            origin = "http://127.0.0.1:25587"
            env = {
                **{key: os.environ[key] for key in ("PATH", "HOME", "LANG", "TZ")},
                "PYTHONPATH": str(HERE), "PYTHONDONTWRITEBYTECODE": "1",
                "FORI_TEST_PG_ADMIN": admin.rsplit("/", 1)[0] + "/postgres",
                "FORI_REDIS_URL": "redis://127.0.0.1:25581/1",
                "FORI_SECRET_KEY": secrets.token_hex(32), "FORI_ENV": "test",
                "FORI_PLATFORM_API_URL": "http://127.0.0.1:1",
                "FORI_PUBLIC_URL": origin, "FORI_APPLY_URL": origin,
                "CHROMIUM": "/usr/bin/chromium", "NO_PROXY": "127.0.0.1,localhost,::1",
                "HTTP_PROXY": "http://127.0.0.1:1", "HTTPS_PROXY": "http://127.0.0.1:1",
            }
            apply_phase("collection")
            code, raw = run_tests(repo, suite, env, 540)
    finally:
        for path in created:
            path.unlink()
    views = json.loads(receipt.OUT.read_bytes())["apply"]["views"]
    passed = (
        code == 0 and re.search(r"\b4 passed\b", raw) is not None
        and set(views) == receipt.MATRIX
        and all(
            item.get("step") == "complete" and item.get("records") == ["draft", "submitted", "corrected"]
            and item.get("health_status") == 200
            and item.get("posts") == 5 and item.get("menus") == 2
            and item.get("blocked") == item.get("page_errors") == 0
            for item in views.values()
        )
    )
    extra = {} if passed else {"locations": re.findall(
        r"\b(?:test_team_apply|conftest|receipt)[.]py:[0-9]+\b", raw,
    )[-6:]}
    apply_phase("complete" if passed else "incomplete", passed=passed, **extra)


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
                receipt.update(product, row["phase"], error=reason)
            row = json.loads(receipt.OUT.read_bytes())["products"][product]
            print(product, row["phase"], flush=True)
    finally:
        test.unlink()
    try:
        signed_out(manager)
    except Exception as exc:
        phase = json.loads(receipt.OUT.read_bytes())["apply"]["phase"]
        reason = "timeout" if isinstance(exc, (sp.TimeoutExpired, TimeoutError)) else "setup-or-process"
        apply_phase(phase, error=reason)
    report = json.loads(receipt.OUT.read_bytes())
    print("fori-apply", report["apply"]["phase"], flush=True)
    passed = all(item["passed"] for item in report["products"].values()) and report["apply"]["passed"]
    report.update(passed=passed, phase="complete" if passed else "incomplete",
                  seconds=round(monotonic() - start, 2), finished=datetime.now(UTC).isoformat())
    receipt.save(report)
    return 0 if passed else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit("Team navigation stopped, see team-nav.json") from None

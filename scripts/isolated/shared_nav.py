"""Build the signed-in workspaces and Tik portal serially, keeping only bounded receipts."""

from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
from time import monotonic

import guides
import journeys
import theme

ROOT = Path("/work/shared-nav")
CORE = ROOT / "resana-core"
RESULT = guides.OUT / "shared-nav.json"
PRODUCTS = ("tik", "vaght")
MATRIX = (("en", 1440), ("fa", 375), ("fa", 1440), ("en", 375))
STEPS = (
    "signin", "header", "account", "theme", "language", "feature-menu",
    "navigation", "command-dialog", "command-return", "pins", "text-links", "filter",
)
DETAIL = {
    "tik": ("dialog-order", "archive-cancel"),
    "vaght": ("event-detail", "event-preview", "breadcrumb-return", "host-preview",
              "public-list", "date-grid", "calendar-switch", "preview-locale"),
}
SUITE = "tests/integration/test_shared_navigation.py"
CANDIDATE_SUITE = "tests/integration/test_tik_candidate_nav.py"
NOTICE_SUITE = "tests/integration/test_tik_notice_nav.py"
NOTICE_STEPS = (
    "invitation", "signin", "consent", "work-form", "work-code", "manual-review",
    "delivery", "open", "send", "reload", "reopen", "back", "candidate-copy", "saved-copy",
)
# Switch to True to require the same submitted year typed in Persian digits in both FA cases.
PERSIAN_YEAR = False
CANDIDATE_STEPS = (
    "invitation", "entry", "language", "disclosures", "signin", "controls", "empty-submit",
    "first-review", "return", "correction", "confirm", "reload", "details", "withdraw", "receipt",
)


def save(report):
    tmp = RESULT.with_suffix(".part")
    tmp.write_text(json.dumps(report, indent=2) + "\n")
    tmp.replace(RESULT)


def checkpoint(product, phase, **fields):
    report = json.loads(RESULT.read_bytes())
    row = report[product] if product in ("candidate", "notice") else report["products"][product]
    row.update(phase=phase, **fields)
    save(report)


def build(product, manager):
    portal = product == "candidate"
    repo = ROOT / ("tik" if portal else product)
    name = "portal" if portal else "web"
    app = repo / "apps" / name
    assert not any((d / name).exists() for d in (repo, app) for name in (
        ".env", ".env.local", ".env.production", ".env.production.local",
    ))
    assert json.loads((repo / "package.json").read_bytes())["packageManager"] == "pnpm@12.14.0"
    assert not (app / ".venv").exists()
    if portal:
        # Reuse the already pinned Tik API and workspace install after the panel run.
        assert (repo / ".venv/bin/python").is_file()
    else:
        assert not (repo / ".venv").exists()
        checkpoint(product, "sync")
        journeys.invoke(repo, "uv", "sync", "--locked", "--all-packages", "--python", "3.14")
        checkpoint(product, "install")
        portal_filter = ("--filter", "portal...") if product == "tik" else ()
        journeys.invoke(repo, "node", manager, "--filter", "web...", *portal_filter,
                        "install", "--frozen-lockfile", "--ignore-scripts")
    checkpoint(product, "build")
    journeys.invoke(app, "node", "scripts/brand-assets.mjs")
    journeys.invoke(app, "node", "node_modules/next/dist/bin/next", "build", "--webpack")
    server = app / ".next/standalone/apps" / name
    assert (server / "server.js").is_file()
    for folder in ("public", ".next/static"):
        shutil.copytree(app / folder, server / folder, dirs_exist_ok=True)


def exercise(product, urls):
    portal = product in ("candidate", "notice")
    suite = {"notice": NOTICE_SUITE, "candidate": CANDIDATE_SUITE}.get(product, SUITE)
    env = {
        **{k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TZ")},
        "PYTHONPATH": os.pathsep.join((str(guides.JOB), str(CORE / "tests/integration"))),
        "PYTHONDONTWRITEBYTECODE": "1", "SHARED_NAV_PRODUCT": "tik" if portal else product,
        "SHARED_NAV_PORTAL": "1" if portal else "0",
        "SHARED_NAV_NOTICE": "1" if product == "notice" else "0",
        "CORE_ENV": "test", "CORE_AI_CATALOG_REFRESH_HOURS": "0",
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "HTTP_PROXY": "http://127.0.0.1:1", "HTTPS_PROXY": "http://127.0.0.1:1",
        **urls,
    }
    checkpoint(product, "collection")
    command = [
        ".venv/bin/python", "-m", "pytest", "-q", "--tb=short", "--show-capture=no",
        "--assert=plain", "-p", "no:cacheprovider", suite,
    ]
    with subprocess.Popen(command, cwd=CORE, env=env, start_new_session=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        try:
            raw = process.communicate(timeout=520)[0].decode(errors="replace")
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise

    report = json.loads(RESULT.read_bytes())
    row = report[product] if portal else report["products"][product]
    zero = bool(re.search(r"^live model requests: 0\s*$", raw, re.MULTILINE))
    cases = row["cases"]
    if product == "notice":
        ok = (
            process.returncode == 0 and "1 passed" in raw and zero
            and row["phase"] == "replies-verified"
            and set(cases) == {f"{lang}-{width}" for lang, width in MATRIX}
            and all(item.get("passed") is True and item["canonical"] and item["handoff"]
                    and item["persian_year"] == (PERSIAN_YEAR and key.startswith("fa-"))
                    and item["page_errors"] == item["blocked"] == 0
                    and item["reply_posts"] == 1 and item["verified"] == list(NOTICE_STEPS)
                    for key, item in cases.items())
        )
        extra = {} if ok else {"locations": re.findall(
            r"\b(?:shared_views|shared_fixture|tik_candidate|test_tik_notice_nav|conftest|harness)\.py:[0-9]+\b", raw,
        )[-4:]}
        checkpoint(product, row["phase"], zero_model_requests_confirmed=zero, **extra)
        return ok
    if portal:
        ok = (
            process.returncode == 0 and "1 passed" in raw and zero
            and row["phase"] == "withdrawals-verified"
            and set(cases) == {f"{lang}-{width}" for lang, width in MATRIX}
            and all(item.get("passed") is True and item["entry_locale"] and item["back_locale"]
                    and item["page_errors"] == item["blocked"] == 0
                    and item["verified"] == list(CANDIDATE_STEPS) for item in cases.values())
        )
        extra = {} if ok else {"locations": re.findall(
            r"\b(?:shared_views|shared_fixture|test_tik_candidate_nav|conftest|harness)\.py:[0-9]+\b", raw,
        )[-4:]}
        checkpoint(product, row["phase"], zero_model_requests_confirmed=zero, **extra)
        return ok
    ok = (
        process.returncode == 0 and "1 passed" in raw and zero
        and row["phase"] == "unchanged"
        and set(cases) == {f"{lang}-{width}" for lang, width in MATRIX}
        and all(item.get("passed") is True and item["pins"] == item["destinations"] == 2
                and (product != "vaght" or (
                    item["host_locale"] and item["event_locale"]
                    and item["same_date"] and item["slot_count"] > 0
                ))
                and item["verified"] == [*STEPS, *DETAIL[product]] for item in cases.values())
    )
    extra = {} if ok else {"locations": re.findall(
        r"\b(?:shared_views|test_shared_navigation|conftest|harness)\.py:[0-9]+\b", raw,
    )[-4:]}
    checkpoint(product, row["phase"], zero_model_requests_confirmed=zero, **extra)
    return ok


def main():
    assert Path.cwd() == Path("/work") and Path(__file__).resolve().parent == guides.JOB
    assert (Path.cwd() / ".resana-opensandbox").is_file()
    assert json.loads((guides.OUT / "runtime.json").read_bytes())["task"] == "shared-nav"
    pins = json.loads((guides.JOB / "revisions.json").read_bytes())
    assert set(pins) == {"resana-core", *PRODUCTS}
    assert all(re.fullmatch("[a-f0-9]{40}", value) for value in pins.values())
    start = monotonic()
    report = {"passed": False, "phase": "sources", "revisions": pins, "products": {
        slug: {"passed": False, "phase": "queued", "cases": {}} for slug in PRODUCTS
    }}
    report["candidate"] = {"passed": False, "phase": "queued", "cases": {}}
    report["notice"] = {"passed": False, "phase": "queued", "cases": {}}
    save(report)
    ROOT.mkdir()
    guides.ROOT.mkdir()
    for slug, sha in pins.items():
        guides.fetch(slug, sha, ROOT / slug)
    report["phase"] = "tools"
    save(report)
    node = theme.npm("node-linux-x64", theme.NODE)
    os.environ["PATH"] = str(node) + ":" + os.environ["PATH"]
    manager = theme.npm("pnpm", "12.14.0") / theme.PNPM["12.14.0"]
    assert not (CORE / ".env").exists() and not (CORE / ".venv").exists()
    journeys.invoke(CORE, "uv", "sync", "--locked", "--python", "3.14")
    with (CORE / SUITE).open("xb") as test:
        test.write((guides.JOB / "shared_fixture.py").read_bytes())
    report["phase"] = "products"
    save(report)
    try:
        for product in PRODUCTS:
            try:
                build(product, manager)
                checkpoint(product, "database")
                with journeys.database("resana-core") as urls:
                    ok = exercise(product, urls)
                if ok:
                    checkpoint(product, "complete", passed=True)
            except Exception as error:
                row = json.loads(RESULT.read_bytes())["products"][product]
                checkpoint(product, row["phase"], error=(
                    "timeout" if isinstance(error, (TimeoutError, subprocess.TimeoutExpired))
                    else "setup-or-process"
                ))
            row = json.loads(RESULT.read_bytes())["products"][product]
            print(product, row["phase"], flush=True)
    finally:
        (CORE / SUITE).unlink()
    try:
        build("candidate", manager)
        with (CORE / CANDIDATE_SUITE).open("xb") as test:
            test.write((guides.JOB / "tik_candidate.py").read_bytes())
        try:
            checkpoint("candidate", "database")
            with journeys.database("resana-core") as urls:
                ok = exercise("candidate", urls)
            if ok:
                checkpoint("candidate", "complete", passed=True)
        finally:
            (CORE / CANDIDATE_SUITE).unlink()
    except Exception as error:
        row = json.loads(RESULT.read_bytes())["candidate"]
        checkpoint("candidate", row["phase"], error=(
            "timeout" if isinstance(error, (TimeoutError, subprocess.TimeoutExpired))
            else "setup-or-process"
        ))
    # Reuse the compiled Tik apps. Give notices their own services, accounts and browser run.
    try:
        with (CORE / NOTICE_SUITE).open("xb") as test:
            test.write((guides.JOB / "tik_notice.py").read_bytes())
        try:
            checkpoint("notice", "database")
            with journeys.database("resana-core") as urls:
                ok = exercise("notice", urls)
            if ok:
                checkpoint("notice", "complete", passed=True)
        finally:
            (CORE / NOTICE_SUITE).unlink()
    except Exception as error:
        row = json.loads(RESULT.read_bytes())["notice"]
        checkpoint("notice", row["phase"], error=(
            "timeout" if isinstance(error, (TimeoutError, subprocess.TimeoutExpired))
            else "setup-or-process"
        ))
    report = json.loads(RESULT.read_bytes())
    passed = (report["candidate"]["passed"] and report["notice"]["passed"]
              and all(row["passed"] for row in report["products"].values()))
    report.update(passed=passed, phase="complete" if passed else "incomplete",
                  seconds=round(monotonic() - start, 2), finished=datetime.now(UTC).isoformat())
    save(report)
    return 0 if passed else 1


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit("See shared-nav.json for the last completed phase") from None

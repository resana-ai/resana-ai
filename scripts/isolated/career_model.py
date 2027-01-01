"""One CPU model, isolated synthetic career accounts, and aggregate evidence only."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import signal
import subprocess as sp
import sys
import tarfile
from time import monotonic
from xml.etree import ElementTree

import guides
import inference
from registry import ROOT

sys.path.insert(0, str(guides.JOB / "career"))
from runner import CORE, JOB, SOURCE, services, sync

TASK = "career-model"
OUTPUT = guides.OUT / (TASK + ".json")
PRODUCTS = ("jaryan", "masir", "jooya")
# Two model turns per settled tool, except for Core's own rejection receipt.
# The second and third products each make two additional writing requests.
EXPECTED = {"jaryan": 7, "masir": 6, "jooya": 6}
# After a failed full journey, check only later, unvisited cases. Each one gets a
# new pytest process, account, two databases and private services. No retries.
FOLLOWUPS = {
    "jaryan": {"reject-en": 1, "approve-fa": 2, "unsave-fa": 2},
    "masir": {"correct-fa": 1, "quiet-hours-en": 2, "quiet-hours-fa": 2},
    "jooya": {"letter-en": 1, "letter-fa": 1, "draft-fa": 2},
}
TARGET = "tests/integration/test_model_career.py"
MAILPIT = "https://github.com/axllent/mailpit/releases/download/v1.35.1/mailpit-linux-amd64.tar.gz"
SHA256 = "f4c0d62fcb32faa9747037990dc7667a255224055c9ed482511448fd85e94e20"


def install():
    sp.run([
        "apt-get", "-qq", "install", "-y", "--no-install-recommends",
        "postgresql-17", "postgresql-client-17", "util-linux", "valkey-server",
        "libmagic1", "libpango-1.0-0", "libpangoft2-1.0-0", "libharfbuzz-subset0",
        "libcairo2", "libgomp1", "libcurl4t64", "fontconfig", "fonts-dejavu-core",
    ], umask=0o022, capture_output=True, timeout=300, check=True)
    archive = ROOT / "mailpit.tar.gz"
    sp.run(["curl", "-qfsSL", "--retry", "3", "--max-time", "120", "-o", archive, MAILPIT],
           capture_output=True, timeout=180, check=True)
    assert guides.digest(archive) == SHA256
    with tarfile.open(archive) as tar:
        assert tar.getmember("mailpit").isfile()
        tar.extract("mailpit", path="/work", filter="data")
    Path("/work/mailpit").chmod(0o700)


def run_product(product, urls, row, timeout, diagnostic=""):
    expected = FOLLOWUPS[product][diagnostic] if diagnostic else EXPECTED[product]
    suffix = "-" + diagnostic if diagnostic else ""
    xml = ROOT / f"{product}{suffix}.xml"
    env = {
        **{k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TZ")},
        **urls,
        "PYTHONPATH": os.pathsep.join(map(str, (JOB, guides.JOB, CORE / "tests/integration"))),
        "PYTHONDONTWRITEBYTECODE": "1",
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "HTTP_PROXY": "http://127.0.0.1:1",
        "HTTPS_PROXY": "http://127.0.0.1:1",
        "CORE_ENV": "test",
        "CORE_AI_CATALOG_REFRESH_HOURS": "0",
        "CAREER_PRODUCT": product,
        "CAREER_DIAGNOSTIC": diagnostic,
    }
    with sp.Popen(
        [".venv/bin/python", "-m", "pytest", "-q", "--tb=short", "--show-capture=no",
         "--assert=plain", "-p", "no:cacheprovider", "--junitxml", xml, TARGET],
        cwd=CORE, env=env, stdout=sp.PIPE, stderr=sp.STDOUT, start_new_session=True,
    ) as process:
        try:
            log = process.communicate(timeout=timeout)[0].decode(errors="replace")
        except sp.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise
    row["exit"] = process.returncode
    row["counted_requests"] = [
        int(n) for n in re.findall(r"(?m)^live model requests: ([0-9]+)\s*$", log)
    ]
    # Keep captured traces, prompts, addresses, request IDs and answers in the sandbox.
    if process.returncode:
        row["locations"] = re.findall(
            r"\b(?:test_model_career|model_turn|exercise|flows|actions|harness|conftest)\.py:[0-9]+",
            log,
        )[-8:]
        return False
    cases = ElementTree.parse(xml).findall(".//testcase")
    trial = json.loads((ROOT / f"{product}{suffix}-trial.json").read_bytes())
    return (
        len(cases) == 1 and not list(cases[0])
        and row["counted_requests"] == [expected]
        and trial["verified_requests"] == expected
        and trial["diagnostic_only"] is bool(diagnostic)
        and trial["phase"] == "complete" and trial["passed"] is True
        and trial["input_tokens"] > 0 and trial["output_tokens"] > 0
    )


def main():
    runtime = json.loads((guides.OUT / "runtime.json").read_bytes())
    if (not __debug__ or sys.version_info[:2] != (3, 14) or os.getuid() != 0
            or Path.cwd() != Path("/work") or not Path(".resana-opensandbox").is_file()
            or not Path.home().is_relative_to("/work") or Path("/var/run/docker.sock").exists()
            or runtime["task"] != TASK or not runtime["opensandbox"] or runtime["arch"] != "x86_64"):
        raise RuntimeError("Use the disposable CPU task")
    assert not any(os.environ.get(k) for k in (
        "GITHUB_TOKEN", "GH_TOKEN", "OPENAI_API_KEY", "OPENROUTER_API_KEY",
        "CORE_AI_OPENROUTER_API_KEY", "CORE_LLM_PROVIDERS",
    ))
    os.umask(0o077)
    os.environ.update(DEBIAN_FRONTEND="noninteractive", LANG="C.UTF-8", TZ="UTC",
                      UV_PYTHON_DOWNLOADS="never", UV_CONCURRENT_BUILDS="1",
                      PYTHONDONTWRITEBYTECODE="1", PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD="1")
    suite = (guides.JOB / "career-model-suite").read_text().strip()
    assert suite in (*PRODUCTS, "all")
    selected = PRODUCTS if suite == "all" else (suite,)
    pins = json.loads((guides.JOB / "revisions.json").read_bytes())
    assert set(pins) == {"resana-core", *PRODUCTS}
    assert all(re.fullmatch("[0-9a-f]{40}", sha) for sha in pins.values())
    report = {
        "passed": False, "scope": "Synthetic local CPU inference", "suite": suite,
        "revisions": pins, "artifacts": {},
        "products": {p: {"passed": False, "expected_requests": EXPECTED[p]} for p in selected},
    }
    started = monotonic()

    def save(phase):
        report.update(phase=phase, seconds=round(monotonic() - started, 2))
        for product, row in report["products"].items():
            result = ROOT / f"{product}-trial.json"
            if result.is_file():
                row["trial"] = json.loads(result.read_bytes())
            for name, item in row.get("diagnostics", {}).items():
                result = ROOT / f"{product}-{name}-trial.json"
                if result.is_file():
                    item["trial"] = json.loads(result.read_bytes())
        temp = OUTPUT.with_suffix(".tmp")
        temp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        temp.replace(OUTPUT)

    try:
        ROOT.mkdir()
        guides.ROOT.mkdir()
        SOURCE.mkdir()
        save("source")
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(guides.fetch, key, pins[key], SOURCE / key)
                    for key in ("resana-core", *selected)]
            for job in jobs:
                job.result()
        save("install")
        install()
        save("sync")
        for key in ("resana-core", *selected):
            repo = SOURCE / key
            assert not (repo / ".env").exists() and not (repo / ".venv").exists()
            sync(repo)
        with (CORE / TARGET).open("x") as test:
            test.write((guides.JOB / "model_cases.py").read_text())
        with inference.server(report, save):
            for product in selected:
                row = report["products"][product]
                save("database")
                try:
                    with services(product) as urls:
                        save("trial")
                        remaining = 2630 - (monotonic() - started)
                        if remaining < 60:
                            raise TimeoutError
                        ok = run_product(product, urls, row, min(remaining, 2250 if len(selected) == 1 else 1350))
                    row["passed"] = ok
                except (TimeoutError, sp.TimeoutExpired):
                    row["failure"] = "timeout"
                except Exception:
                    row["failure"] = "setup-or-receipt"
                save("review")
            # Never let a diagnostic change the full result or displace the
            # ordinary attempts in the combined task.
            for product in selected:
                row = report["products"][product]
                cases = row.get("trial", {}).get("cases", [])
                if row["passed"] or not cases or "failure" in row:
                    continue
                attempted = {f"{case['case']}-{case['locale']}" for case in cases}
                for name, count in FOLLOWUPS[product].items():
                    if name in attempted:
                        continue
                    item = {"passed": False, "expected_requests": count}
                    row.setdefault("diagnostics", {})[name] = item
                    if monotonic() - started > 2480:
                        item["failure"] = "time-remaining"
                        continue
                    save("independent")
                    try:
                        with services(product) as urls:
                            left = 2630 - (monotonic() - started)
                            if left < 60:
                                raise TimeoutError
                            ok = run_product(product, urls, item, min(left, 930), name)
                        item["passed"] = ok
                    except (TimeoutError, sp.TimeoutExpired):
                        item["failure"] = "timeout"
                    except Exception:
                        item["failure"] = "setup-or-receipt"
                    save("review")
        report["passed"] = all(row["passed"] for row in report["products"].values())
        report["finished"] = datetime.now(UTC).isoformat()
        save("complete" if report["passed"] else "incomplete")
    except Exception:
        save(report.get("phase", "initialize"))
        raise SystemExit("CPU career stage stopped. Check the aggregate receipt.") from None
    if not report["passed"]:
        raise SystemExit("One or more local career checks remain unverified.")


if __name__ == "__main__":
    main()

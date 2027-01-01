"""Run the product's public budgets with an isolated CLI and anonymous Chromium."""

import asyncio
import json
import math
from pathlib import Path
import re
import tempfile

import receipt

VERSION = "0.15.1"
TOOL = Path.home() / "lhci"
CLI = TOOL / "node_modules/.bin/lhci"
CHROME = Path("/usr/bin/chromium")
CONFIG = Path("/work/src/niroo/apps/web/lighthouserc.json")
PAGES = ("home", "job", "report")
CATEGORIES = ("performance", "accessibility", "best-practices", "seo")
TIMINGS = (
    "timeToFirstByte", "firstContentfulPaint", "largestContentfulPaint",
    "speedIndex", "totalBlockingTime", "observedFirstContentfulPaint",
    "observedLargestContentfulPaint",
)


def install(pnpm, invoke):
    receipt.update(phase="lighthouse-install")
    assert TOOL.parent.parent == Path("/work") and TOOL.parent.name.startswith("hire-nav.")
    TOOL.mkdir(mode=0o700)
    package = {"private": True, "dependencies": {"@lhci/cli": VERSION}}
    (TOOL / "package.json").write_text(json.dumps(package))
    invoke("node", pnpm, "install", "--ignore-scripts", "--no-frozen-lockfile",
           "--network-concurrency=4", directory=TOOL)
    manifest = TOOL / "node_modules/@lhci/cli/package.json"
    assert json.loads(manifest.read_bytes())["version"] == VERSION
    assert CLI.is_file() and CHROME.is_file()
    receipt.update(lhci_cli=VERSION)


def complete(data):
    result = data.get("lighthouse", {})
    return (
        data.get("bundler") == "turbopack"
        and data.get("vacancy_open") is True and data.get("original_draft_preserved") is True
        and result.get("assertions_passed") is True
        and all(len(result["runs"][page]) == 3 for page in PAGES)
    )


def number(value):
    assert type(value) in (float, int) and math.isfinite(value) and value >= 0
    return value


def resources(requests, kind):
    rows = [row for row in requests if row.get("resourceType") == kind]
    assert rows
    return {
        "requests": len(rows),
        "transfer_bytes": sum(number(row["transferSize"]) for row in rows),
        "resource_bytes": sum(number(row["resourceSize"]) for row in rows),
    }


def summarize(lhr):
    audits = lhr["audits"]
    assert not lhr.get("runtimeError") and audits["http-status-code"]["score"] == 1
    scores = {key: number(lhr["categories"][key]["score"]) for key in CATEGORIES}
    assert all(score <= 1 for score in scores.values())
    requests = audits["network-requests"]["details"]["items"]
    timing = audits["metrics"]["details"]["items"][0]
    return {
        "scores": scores,
        "ms": {key: number(timing[key]) for key in TIMINGS},
        "cls": number(timing["cumulativeLayoutShift"]),
        "css": resources(requests, "Stylesheet"),
        "js": resources(requests, "Script"),
        "transfer_bytes": sum(number(row["transferSize"]) for row in requests),
    }


async def command(work, env, action, *args):
    child = await asyncio.create_subprocess_exec(
        CLI, action, "--config=" + str(CONFIG), *args, cwd=work, env=env,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        return await asyncio.wait_for(child.wait(), 660 if action == "collect" else 60)
    except TimeoutError:
        child.kill()
        await child.wait()
        receipt.update(failure="lighthouse-timeout")
        raise


async def measure(web, code, runtime):
    receipt.update(phase="lighthouse-config")
    assert web == "http://127.0.0.1:25584" and re.fullmatch(r"[A-Za-z0-9_-]{3,40}", code)
    assert Path("/work/job/hire-nav/lighthouse").is_file()
    config = json.loads(CONFIG.read_bytes())["ci"]
    settings = config["collect"]["settings"]
    assert config["collect"]["numberOfRuns"] == 3 and config["assert"]["assertMatrix"]
    assert set(settings["onlyCategories"]) == set(CATEGORIES)
    urls = {web + "/": "home", web + "/j/" + code: "job", web + "/report": "report"}
    # Chromium bypasses its proxy for loopback. Use only the checked-in Chrome flags
    # plus a closed proxy for external requests. Never pass pytest or service secrets.
    flags = settings["chromeFlags"] + " --proxy-server=http://127.0.0.1:1"
    env = {key: runtime[key] for key in (
        "PATH", "LANG", "TZ", "NO_PROXY", "HTTP_PROXY", "HTTPS_PROXY",
    )}
    runs = {page: [] for page in PAGES}
    result = {"assertions_passed": False, "runs": runs}
    with tempfile.TemporaryDirectory(dir=TOOL) as directory:
        work = Path(directory)
        env.update(HOME=directory, TMPDIR=directory, CHROME_PATH=str(CHROME),
                   NO_UPDATE_NOTIFIER="1")
        receipt.update(phase="lighthouse-collect", lighthouse=result)
        status = await command(
            work, env, "collect", "--chromePath=" + str(CHROME),
            "--settings.chromeFlags=" + flags, *("--url=" + url for url in urls),
        )
        receipt.update(phase="lighthouse-aggregate")
        for path in sorted((work / ".lighthouseci").glob("lhr-*.json")):
            raw = json.loads(path.read_bytes())
            url = raw["requestedUrl"]
            assert url in urls and raw["finalDisplayedUrl"] == url
            runs[urls[url]].append(summarize(raw))
            receipt.update(lighthouse=result)
        if status or any(len(rows) != 3 for rows in runs.values()):
            receipt.update(phase="lighthouse-collect", failure="lighthouse-incomplete")
            raise RuntimeError("incomplete Lighthouse collection")
        # Let LHCI choose median-run and apply every original assertion. No upload.
        receipt.update(phase="lighthouse-assert")
        if await command(work, env, "assert"):
            receipt.update(failure="lighthouse-assert")
            raise RuntimeError("Lighthouse assertion failed")
        result["assertions_passed"] = True
        receipt.update(lighthouse=result)

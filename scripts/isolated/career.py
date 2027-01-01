"""Run the signed-in career checks against four published application snapshots."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import subprocess
import time

import guides

REPOS = ("resana-core", "jaryan", "masir", "jooya")
PAIRED = {
    "jaryan": ("mixed-tracker", "date-column"),
    "masir": ("quiet-hours",),
    "jooya": ("dismiss", "recover"),
}
RESULT = guides.OUT / "career.json"
ROOT = Path("/work/src")


def main():
    if any(os.environ.get(key) for key in ("OPENROUTER_API_KEY", "GITHUB_TOKEN", "GH_TOKEN")):
        raise RuntimeError("Only synthetic accounts are supported")
    revisions = json.loads((guides.JOB / "revisions.json").read_bytes())
    if set(revisions) != set(REPOS) or not all(
        re.fullmatch("[0-9a-f]{40}", revision) for revision in revisions.values()
    ):
        raise ValueError("Expected four pinned public sources")
    started = time.monotonic()
    done = False
    RESULT.write_text(json.dumps({"passed": False, "phase": "source"}))
    try:
        guides.ROOT.mkdir()
        ROOT.mkdir()
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(guides.fetch, key, revisions[key], ROOT / key) for key in REPOS]
            for job in jobs:
                job.result()
        subprocess.run(["bash", "/work/job/career/run.sh"], check=True, timeout=2670)
        done = True
    finally:
        report = json.loads(RESULT.read_bytes())
        products = report.get("products", {})
        complete = (
            done and report.get("passed") is True and report.get("phase") == "complete"
            and set(products) == set(REPOS[1:])
            and all(item.get("passed") is True
                    and item.get("zero_model_requests_confirmed") is True
                    and item.get("phase") == "complete"
                    and set(item.get("workspace_views", {})) == {"en-1440", "fa-1440", "en-375", "fa-375"}
                    and all(view.get("passed") is True and view.get("blocked_writes") == 0
                            and view.get("command_focus") is True
                            and view.get("history_return") is True
                            and view.get("menus") == view.get("markers") == view.get("text_destinations") == 4
                            and view.get("records") == {"jaryan": 1, "masir": 3, "jooya": 2}[product]
                            for view in item["workspace_views"].values())
                    and all(check + "-" + lang in item["verified"]
                            for check in ("playbook", "filters", "detail", "clarification",
                                          *PAIRED[product], "workspace-375", "workspace-1440")
                            for lang in ("en", "fa"))
                    for product, item in products.items())
        )
        report.update(
            passed=complete, revisions=revisions,
            seconds=round(time.monotonic() - started, 2),
            finished=datetime.now(UTC).isoformat(),
        )
        RESULT.write_text(json.dumps(report, indent=2) + "\n")
    if not complete:
        raise SystemExit("One or more signed-in workflows still require attention")


if __name__ == "__main__":
    main()

"""The launcher and the isolated pytest worker share this aggregate record."""

import json
from pathlib import Path

REPORT = Path("/work/output/hire-nav.json")
VIEWS = (("en", 1440), ("fa", 375), ("fa", 1440), ("en", 375))
CHECKS = (
    "sign-in", "palette", "approvals", "navigation", "diagram", "search",
    "language", "theme", "clear", "project", "dismiss", "unchanged",
)


def read():
    return json.loads(REPORT.read_bytes())


def write(report):
    temp = REPORT.with_suffix(".tmp")
    temp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    temp.replace(REPORT)


def update(**values):
    write({**read(), **values})


def start(view, touch):
    data = read()
    data["views"][view] = {"touch": touch, "passed": False, "verified": []}
    write(data)


def checked(view, step):
    data = read()
    row = data["views"][view]
    assert step == CHECKS[len(row["verified"])]
    row["verified"].append(step)
    write(data)


def finish(view, *, passed, errors, forbidden, failed):
    data = read()
    row = data["views"][view]
    row.update(
        page_errors=errors, blocked=forbidden, http_errors=failed,
        passed=passed and not any((errors, forbidden, failed)) and tuple(row["verified"]) == CHECKS,
    )
    write(data)


def complete():
    data = read()
    views = data["views"]
    return (
        set(views) == {f"{language}-{width}" for language, width in VIEWS}
        and all(item["passed"] and tuple(item["verified"]) == CHECKS for item in views.values())
        and data.get("draft_unchanged") is True
        and data.get("zero_model_requests_confirmed") is True
    )

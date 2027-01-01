"""Only fixed scenario labels, counters and boolean verdicts go into the receipt."""

import json
import os
from pathlib import Path

PRODUCTS = ("jaryan", "masir", "jooya")
REPORT = Path("/work/output/career.json")
STAGES = (
    "setup", "sync", "install", "build", "database", "collection", "migrations", "api", "signup",
    "fixtures", "save", "unsave", "tracker", "contact", "reject", "approve",
    "library", "profile", "opportunities", "applications", "draft-request", "draft-record",
    "decline-draft", "browser", "select", "launch",
    "playbook", "render", "filters", "date-column", "date-in-step", "web", "detail",
    "unchanged", "cleanup", "complete",
)


def write(data):
    temp = REPORT.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    temp.replace(REPORT)


def failure(reason, *, http_status=None):
    """Preserve the phase and only report categories chosen by this runner."""
    assert reason in {
        "snapshot-order", "snapshot-schema", "snapshot-database", "http-status",
        "tool-denied", "tool-error", "tool-pending", "tool-rejected", "tool-unexpected",
    }
    product = os.environ["CAREER_PRODUCT"]
    assert product in PRODUCTS
    data = json.loads(REPORT.read_text())
    row = data["products"][product]
    row["failure"] = reason
    if type(http_status) is int and 100 <= http_status <= 599:
        row["http_status"] = http_status
    write(data)


def mark(phase, *, locale=None, passed=None):
    product = os.environ["CAREER_PRODUCT"]
    assert product in PRODUCTS and phase in STAGES
    assert locale in (None, "en", "fa")
    data = json.loads(REPORT.read_text())
    row = data["products"][product]
    row["phase"] = phase
    if locale:
        row["locale"] = locale
    else:
        row.pop("locale", None)
    if passed is not None:
        assert passed in STAGES
        row["verified"].append(passed + ("-" + locale if locale else ""))
    write(data)

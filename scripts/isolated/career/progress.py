"""Only fixed scenario labels, counters and boolean verdicts go into the receipt."""

import json
import os
from pathlib import Path

PRODUCTS = ("jaryan", "masir", "jooya")
REPORT = Path("/work/output/career.json")
STAGES = (
    "setup", "sync", "install", "build", "database", "collection", "migrations", "api", "signup",
    "fixtures", "save", "unsave", "tracker", "contact", "reject", "approve",
    "library", "opportunities", "applications", "browser", "select", "launch",
    "playbook", "render", "filters", "date-column", "date-in-step", "web", "detail",
    "unchanged", "cleanup", "complete",
)


def write(data):
    temp = REPORT.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    temp.replace(REPORT)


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

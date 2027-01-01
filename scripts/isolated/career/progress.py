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
    "playbook", "render", "filters", "date-column", "web", "detail",
    "clarification", "mixed-tracker", "quiet-hours", "dismiss", "recover",
    "workspace-375", "workspace-1440",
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


def navigation(step, lang, stage, counts, statuses):
    """Distinguish a retained route, an ambiguous view and an HTTP error without page data."""
    product = os.environ["CAREER_PRODUCT"]
    assert product in {"masir", "jooya"} and lang in {"en", "fa"}
    assert step in {"library", "book", "book-reload", "draft", "opening", "review", "review-reload"}
    assert stage in {"link", "url", "locale", "status", "main", "heading", "title", "ready"}
    assert set(counts) <= {"headings", "visible_headings", "visible_mains"}
    assert all(type(n) is int and n >= 0 for n in counts.values())
    assert set(statuses) <= {"document", "fetch"}
    assert all(type(n) is int and 100 <= n <= 599 for n in statuses.values())
    data = json.loads(REPORT.read_text())
    data["products"][product].setdefault("navigation", []).append(
        {"step": step, "locale": lang, "stage": stage, **counts, **statuses}
    )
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

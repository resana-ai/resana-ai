"""Only public pins, stage names, counts, flags and source locations leave the lease."""

import json
from pathlib import Path

OUT = Path("/work/output/applicant-nav.json")
PRODUCTS = ("pazir", "kadr")
CODE = {"kadr": "kadr", "pazir": "pazira"}
APP = {"kadr": "careers", "pazir": "portal"}
VIEWS = (("en", 1440), ("fa", 375), ("fa", 1440), ("en", 375))
STEPS = {
    "pazir": ("sign-in", "checklist", "language-menu", "contract", "cancel-correction",
              "documents", "explanation", "first-week", "return", "unchanged"),
    "kadr": ("openings", "faq", "city", "switch-languages", "empty", "reset",
             "vacancy", "apply-destination", "return", "unchanged"),
}


def read():
    return json.loads(OUT.read_bytes())


def save(data):
    temporary = OUT.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    temporary.replace(OUT)


def update(slug, phase, **fields):
    data = read()
    data["products"][slug].update(phase=phase, **fields)
    save(data)


def checkpoint(slug, view):
    data = read()
    row = data["products"][slug]
    row["active"] = view["key"]
    row["views"][view["key"]] = view
    save(data)


def complete(slug, row):
    return (
        row["phase"] == "teardown"
        and row.get("unchanged") is True
        and row.get("records") == (len(VIEWS) if slug == "pazir" else 2)
        and set(row["views"]) == {f"{lang}-{width}" for lang, width in VIEWS}
        and all(
            view.get("passed") is True
            and view["verified"] == list(STEPS[slug])
            and view.get("sign_in_posts") == int(slug == "pazir")
            and view["blocked"] == view["http_errors"] == view["page_errors"] == 0
            for view in row["views"].values()
        )
    )

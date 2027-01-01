"""Only public pins, stage names, counts, flags and source locations leave the lease."""

import json
from pathlib import Path

OUT = Path("/work/output/hire-panels.json")
PRODUCTS = ("kadr", "ahanroba", "pazir")
CODE = {"kadr": "kadr", "ahanroba": "ahanroba", "pazir": "pazira"}
LIST = {"kadr": "/jobs", "ahanroba": "/pools", "pazir": "/new-hires"}
VIEWS = (("en", 1440), ("fa", 375), ("fa", 1440), ("en", 375))
STEPS = (
    "sign-in", "list", "sidebar", "palette", "markers", "alternatives",
    "navigation", "return", "detail", "back", "unchanged",
)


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
        and row.get("records") == 2
        and set(row["views"]) == {f"{lang}-{width}" for lang, width in VIEWS}
        and all(
            view.get("passed") is True
            and view["verified"] == list(STEPS)
            and (slug != "ahanroba" or view.get("pool_focus") == dict.fromkeys(
                ("new", "edit"), "cancel" if view["key"].endswith("-375") else "escape"
            ))
            and view["redirects"] == 3 and view["records"] == 2
            and view["markers"] == view["alternatives"] == 3
            and view["blocked"] == view["http_errors"] == view["page_errors"] == 0
            for view in row["views"].values()
        )
    )

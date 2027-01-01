"""Bound the navigation output to public revisions, known names, counts and verdicts."""

import json
from pathlib import Path

OUT = Path("/work/output/team-nav.json")
PRODUCTS = ("fori", "moaref")
APP = {"fori": "manager", "moaref": "web"}
LIST = {"fori": "/branches", "moaref": "/jobs"}
MIN_RAIL = {"fori": 12, "moaref": 8}
STEPS = ("list", "menus", "navigation", "command", "filter", "records",
         "detail", "return", "markers", "captions", "unchanged")
MATRIX = {f"{lang}-{width}" for lang in ("en", "fa") for width in (375, 1440)}


def save(data):
    temp = OUT.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    temp.replace(OUT)


def update(product, phase, **fields):
    assert product in PRODUCTS
    data = json.loads(OUT.read_bytes())
    data["products"][product].update(phase=phase, **fields)
    save(data)


def checkpoint(product, view, step):
    assert product in PRODUCTS and view["key"] in MATRIX
    assert step in (*STEPS, "complete", "switch")
    data = json.loads(OUT.read_bytes())
    row = data["products"][product]
    row["phase"] = "browser"
    row["active"] = view["key"]
    row["views"][view["key"]] = {**view, "step": step}
    save(data)


def complete(product, row):
    return (
        row.get("phase") == "unchanged"
        and row.get("locale_changes") == 2
        and set(row["views"]) == MATRIX
        and all(
            view.get("step") == "complete"
            and view.get("verified") == list(STEPS)
            and view.get("menus") == 3
            and view.get("rail", 0) >= MIN_RAIL[product]
            and view.get("records") == 2
            and view.get("record_controls", 0) >= (4 if product == "moaref" else 2)
            and view.get("markers") == 3
            and view.get("captions") == 3
            and view.get("inline") == (3 if product == "moaref" else 0)
            and view.get("handbook") == (3 if product == "moaref" else 0)
            and view.get("labels") == ({"fori": 10, "moaref": 14}[product] if view["width"] == 375 else 0)
            and view.get("blocked") == view.get("page_errors") == 0
            for view in row["views"].values()
        )
    )

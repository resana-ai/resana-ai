"""Only aggregate coverage and predefined checkpoints leave the disposable workspace."""

import json
from pathlib import Path

OUT = Path("/work/output/guest-nav.json")
PRODUCTS = ("tavan", "sohbat")
START = {"tavan": "/practice/english-grammar-basic", "sohbat": "/practice"}
PANELS = {"tavan": "/me/attempts", "sohbat": "/practice"}
ROUTES = {
    "tavan": ("/tests", "/me/progress"),
    "sohbat": ("/practice/progress", "/practice#rehearsal"),
}
STEPS = {
    "tavan": (
        "signin", "settings", "handoff", "rules", "flag", "save", "reload",
        "map", "review", "confirm", "receipt", "return", "filter", "restore",
        "pins", "captions", "detail", "persisted",
    ),
    "sohbat": (
        "signin", "pins", "captions", "filter", "restore", "template", "handoff",
        "language", "disclosure", "preflight", "join", "save", "reload", "repeat",
        "answers", "receipt", "return", "detail", "persisted",
    ),
}
DEVICES = (("en", 1440), ("fa", 375), ("fa", 1440), ("en", 375))
MATRIX = {f"{lang}-{width}" for lang, width in DEVICES}


def save(data):
    temp = OUT.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    temp.replace(OUT)


def update(product, phase, **fields):
    assert product in PRODUCTS
    data = json.loads(OUT.read_bytes())
    data["products"][product].update(phase=phase, **fields)
    save(data)


def checkpoint(product, view):
    assert view["key"] in MATRIX and view["step"] in (*STEPS[product], "complete")
    data = json.loads(OUT.read_bytes())
    item = data["products"][product]
    item["phase"] = "browser"
    item["active"] = view["key"]
    item["views"][view["key"]] = view
    save(data)


def completed_view(product, view):
    if not (
        view.get("step") == "complete" and view.get("verified") == list(STEPS[product])
        and view.get("callbacks") == view.get("launches") == view.get("records") == 1
        and view.get("pins") == view.get("destinations") == 2
        and view.get("icons", 0) >= 2 and view.get("actions", 0) > 10
        and view.get("entry_locale_match") is True
        and view.get("blocked") == view.get("http_errors") == view.get("page_errors") == 0
        and "error" not in view
    ):
        return False
    if product == "tavan":
        return view.get("submits") == view.get("saves") == view.get("dialog_returns") == 1
    return (
        view.get("joins") == view.get("disclosures") == view.get("repeats") == 1
        and view.get("answers", 0) > 1 and view.get("menu_returns") == 1
    )


def complete(product, row):
    return (
        row.get("phase") == "checked" and set(row["views"]) == MATRIX
        and all(completed_view(product, view) for view in row["views"].values())
    )


def require_views(product):
    row = json.loads(OUT.read_bytes())["products"][product]
    assert complete(product, row), "Participant navigation incomplete"

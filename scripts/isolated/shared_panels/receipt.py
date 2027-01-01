"""Only aggregate coverage and predefined checkpoints leave the disposable workspace."""

import json
from pathlib import Path

OUT = Path("/work/output/shared-panels.json")
PRODUCTS = ("tavan", "sohbat", "shafaf")
START = {"tavan": "/org/assessments", "sohbat": "/org/kits", "shafaf": "/me"}
ROUTES = {
    "tavan": ("/org/assessments/plan", "/org/items"),
    "sohbat": ("/org/question-bank", "/org/interviews"),
    "shafaf": ("/me/contributions", "/calculator"),
}
STEPS = (
    "signin", "header", "menus", "language", "navigation", "command", "pins",
    "text-links", "records", "detail", "form", "return", "unchanged",
)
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
    assert view["key"] in MATRIX and view["step"] in (*STEPS, "complete")
    data = json.loads(OUT.read_bytes())
    item = data["products"][product]
    item["phase"] = "browser"
    item["active"] = view["key"]
    item["views"][view["key"]] = view
    save(data)


def menu_count(product, mobile):
    return 3 if product == "shafaf" and not mobile else 4


def complete(product, row):
    return (
        row.get("phase") == "unchanged"
        and row.get("records") == 2
        and set(row["views"]) == MATRIX
        and all(
            view.get("step") == "complete"
            and view.get("verified") == list(STEPS)
            and view.get("menus") == menu_count(product, key.endswith("-375"))
            and view.get("menu_guards") == view["menus"]
            and view.get("command_history") is True
            and (product == "shafaf" or not key.endswith("-375") or view.get("drawer_shortcut_guard") is True)
            and (product != "shafaf" or (
                view.get("edit_focus_returns") == 2 and view.get("delete_cancel_return") is True
            ))
            and view.get("switches") == 2
            and view.get("pins") == view.get("destinations") == 2
            and view.get("records") == 2
            and view.get("callbacks") == view.get("signins") == 1
            and view.get("blocked") == view.get("page_errors") == view.get("http_errors") == 0
            and "error" not in view
            for key, view in row["views"].items()
        )
    )


def require_views(product):
    row = json.loads(OUT.read_bytes())["products"][product]
    assert complete(product, row), "Missing signed-in checks"

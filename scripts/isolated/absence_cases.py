"""Synthetic exact outcomes and safe classifications for the isolated inference job."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Example:
    label: str
    locale: str
    text: str
    gregorian: str | None = None
    jalali: str | None = None

    @property
    def expected(self):
        return {"return_date": self.gregorian, "return_date_jalali": self.jalali}


# The original two registered-prompt requests and their exact quality tests
# stay in core_inference.py. These are additional cases, independent of today.
EXTRA = (
    Example("range", "en", "Away from 5 July to 19 July 2029.", gregorian="2029-07-19"),
    Example("named-month", "fa", "از ۷ آبان ۱۴۰۸ به دفتر بازمی‌گردم.", jalali="1408/08/07"),
    Example("jalali-in-english", "en", "I will return on 1408/06/24 (Solar Hijri).", jalali="1408/06/24"),
    Example("gregorian-in-persian", "fa", "روز ۲۰۲۹-۰۱-۲۰ میلادی برمی‌گردم.", gregorian="2029-01-20"),
    Example("imprecise", "en", "I am on leave. I should be back sometime next month."),
    Example("no-return", "fa", "در سفر هستم و در اولین فرصت پیام شما را می‌خوانم."),
)


def indicators(output, expected):
    parts = {}
    for key, sep in (("return_date", "-"), ("return_date_jalali", "/")):
        target = expected.get(key)
        if not target:
            continue
        actual = (output.get(key) or "").split(sep)
        for i, name in enumerate(("year", "month", "day")):
            parts[name + "_exact"] = len(actual) == 3 and actual[i] == target.split(sep)[i]
        parts["date_supplied"] = bool(output.get(key))
    return {
        **parts,
        "keys_exact": set(output) == set(expected),
        "gregorian_exact": "return_date" in output and output["return_date"] == expected["return_date"],
        "jalali_exact": "return_date_jalali" in output
        and output["return_date_jalali"] == expected["return_date_jalali"],
        "abstention_expected": all(v is None for v in expected.values()),
    }


def invalid_categories(problem):
    """Return only predefined labels. The original error can quote model content."""
    if not isinstance(problem, dict) or problem.get("code") != "CORE_AI_INVALID_OUTPUT":
        return ["other-response"]
    errors = problem.get("errors")
    if not isinstance(errors, list) or not errors:
        return ["unclassified"]
    labels = set()
    for error in errors:
        if not isinstance(error, str):
            labels.add("unclassified")
        elif error == "expected a complete JSON answer without actions":
            labels.add("incomplete-or-action")
        elif error == "the answer is not a JSON object" or error.startswith("invalid JSON:"):
            labels.add("json")
        elif error.startswith("return_date:"):
            labels.add("gregorian-field")
        elif error.startswith("return_date_jalali:"):
            labels.add("jalali-field")
        elif error.startswith("$:"):
            labels.add("object-constraint")
        else:
            labels.add("unclassified")
    return sorted(labels)


def check_contract(schema, parse_json_answer):
    """Exercise Core's own parser offline before spending any local inference calls."""
    import json

    missing = {"return_date": None, "return_date_jalali": None}
    gregorian = {"return_date": "2029-07-19", "return_date_jalali": None}
    jalali = {"return_date": None, "return_date_jalali": "1408/08/07"}
    for case in EXTRA:
        value, errors = parse_json_answer(json.dumps(case.expected), schema)
        assert not errors and value == case.expected
        assert (case.gregorian is None or case.jalali is None) and case.locale in {"en", "fa"}
    for invalid in (
        {}, {"return_date": None}, {"return_date_jalali": None}, dict(missing, reason=None),
        dict(gregorian, return_date_jalali=jalali["return_date_jalali"]),
        dict(missing, return_date="null"), dict(missing, return_date_jalali=""),
        dict(missing, return_date="۲۰۲۹-۰۷-۱۹"), dict(missing, return_date_jalali="۱۴۰۸/۰۸/۰۷"),
        dict(missing, return_date="2029/07/19"), dict(missing, return_date_jalali="1408-08-07"),
        dict(missing, return_date="2029-7-19"), dict(missing, return_date_jalali="1408/8/7"),
        dict(missing, return_date="2029-13-10"), dict(missing, return_date_jalali="1408/03/00"),
        dict(missing, return_date_jalali="2029/07/19"), dict(missing, return_date=False),
    ):
        _, errors = parse_json_answer(json.dumps(invalid, ensure_ascii=False), schema)
        assert errors
    assert invalid_categories({"code": "CORE_AI_INVALID_OUTPUT", "errors": [
        "return_date: unexported value", "return_date_jalali: unexported value",
        "$: unexported value", "unexported value",
    ]}) == ["gregorian-field", "jalali-field", "object-constraint", "unclassified"]
    assert invalid_categories({"code": "CORE_AI_INVALID_OUTPUT", "errors": [
        "expected a complete JSON answer without actions", "invalid JSON: unexported value",
    ]}) == ["incomplete-or-action", "json"]

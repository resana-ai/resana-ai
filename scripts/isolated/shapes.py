"""Describe contact layout problems in the public synthetic development split only."""

import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher


def shape(line):
    # Mask all letters and digits. Keep the direction, grouping and separators.
    result = []
    for c in line[:100]:
        if c.isdecimal():
            result.append("D" if c.isascii() else "N")
        elif c.isalpha():
            result.append("a" if c.isascii() else "u")
        elif c.isspace():
            result.append(" ")
        elif c in "+-@:_.()/":
            result.append(c)
        else:
            result.append("~")
    return re.sub(r"([au])\1+", r"\1", "".join(result))


def compare(a, b):
    if not b:
        return "missing"
    if a == b:
        return "match"
    if unicodedata.normalize("NFKC", b) == a:
        return "compatibility"
    if a[::-1] == b:
        return "reversed"
    if a in b:
        return "extra " + shape(b.replace(a, "@"))
    changes = []
    for op, i, j, lo, hi in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op != "equal":
            changes.append(op + ":" + shape(a[i:j]) + ">" + shape(b[lo:hi]))
    return ",".join(changes)[:64]


def collect(labels, inputs, prepared, canonical):
    from kadr_platform.services import documents

    totals = {key: Counter() for key in (
        "email_errors", "pdf_reader_email", "pdf_reader_phone", "missed_pdf_phone_lines",
        "email_lines", "missed_layout_phone_lines", "scan_contact", "pdf_direction",
    )}
    for path, item in prepared.items():
        if not hasattr(item, "document"):
            continue
        fields = item.document.fields
        correct = labels[path]
        if path.endswith(".jpg"):
            for field in ("email", "phone"):
                key = "mobile" if field == "phone" else field
                found = canonical(key, getattr(fields.get(field), "value", None))
                totals["scan_contact"][field + " " + compare(correct[key], found)] += 1
            continue
        if not path.endswith(".pdf"):
            continue
        plain = item.document.pages[0]
        layout = documents._layout_text(inputs[path], 0)
        second = documents.contact_fields([layout])
        mail = canonical("email", getattr(fields.get("email"), "value", None))
        mobile = canonical("mobile", getattr(fields.get("phone"), "value", None))
        totals["pdf_reader_email"][compare(correct["email"], canonical(
            "email", second.get("email", {}).get("value")))] += 1
        totals["pdf_reader_phone"][compare(correct["mobile"], canonical(
            "mobile", second.get("phone", {}).get("value")))] += 1
        if mail != correct["email"]:
            totals["email_errors"][compare(correct["email"], mail)] += 1
            for page in (plain, layout):
                for line in page.splitlines():
                    if "@" in line:
                        totals["email_lines"][("layer " if page == plain else "layout ") + shape(line)] += 1
        if mobile != correct["mobile"]:
            for key, page in (("missed_pdf_phone_lines", plain), ("missed_layout_phone_lines", layout)):
                for line in page.splitlines():
                    if sum(c.isdecimal() for c in line) >= 9:
                        totals[key][shape(line)] += 1
                        digits = "".join(str(unicodedata.decimal(c)) for c in line if c.isdecimal())
                        local = correct["mobile"][1:]
                        order = ("forward" if local in digits else
                                 "reverse" if local[::-1] in digits else "fragmented")
                        totals["pdf_direction"][key + ":" + order] += 1
    return {k: dict(v.most_common(24)) for k, v in totals.items()}

"""Aggregate development scan errors after scoring. No OCR reruns or case outputs."""

import re
from collections import Counter
from io import BytesIO
from time import monotonic

_pixel_seconds = 0.0


def _direction(line, expected):
    from kadr_common.text import to_ascii_digits

    blocks = re.findall(r"[0-9]+", to_ascii_digits(line))
    national = expected[1:]
    digits = "".join(blocks)
    if national in digits:
        return "intact"
    if national[::-1] in digits:
        return "backwards"
    if national in "".join(reversed(blocks)):
        return "reordered groups"
    if national in "".join(block[::-1] for block in blocks):
        return "reversed digits"
    if len(digits) < 5:
        return "few digits"
    if len(digits) < 10:
        return "fragment"
    return "other"


def _geometry(raw):
    from PIL import Image

    from kadr_intake import image_contacts

    with Image.open(BytesIO(raw), formats=["JPEG"]) as image:
        if max(image.size) > 6000 or image.width * image.height > 10_000_000:
            return "large"
        align = getattr(image_contacts, "aligned_scan", None)
        source = (align(image) if align else None) or image
        header = source.crop((0, 0, source.width, source.height // 2)).convert("L")
    rows = image_contacts._rows(header, 130)
    if not rows:
        return "no bands"
    first = rows[0][1]
    heading = "title" if first.height >= 12 and first.width < first.height * 42 else "rule"
    value_row = getattr(image_contacts, "_value_row", None)
    if value_row and any(value_row(row, 11, 17) for row in rows):
        return heading + " colon"
    if any(11 <= len(glyphs) <= 17 and band.height >= 10 for glyphs, band in rows):
        return heading + " isolated"
    return heading + " joined"


def analyze(totals, document, raw, expected, canonical):
    from kadr_common.text import clean_fa
    from kadr_intake import image_contacts
    from kadr_intake.resume_fields import resume_fields

    def record(group, *values):
        totals.setdefault("scan_" + group, Counter())[" ".join(values)] += 1

    def outcome(actual, key):
        if not actual:
            return "missing"
        return "match" if actual == expected[key] else "wrong"

    lines = [text for page in document.pages[:1]
             for s in page[:4000].splitlines() if (text := clean_fa(s))][:12]
    fields = resume_fields(document)
    first = canonical("name", lines[0]) if lines else ""
    person = outcome(canonical("name", getattr(fields.get("name"), "value", None)), "name")
    name = expected["name"]
    source = "crop" if "name" in document.fields else "page"
    title = ("first" if first == name else "contained" if name in first else
             "later" if any(name in canonical("name", row) for row in lines[1:]) else "absent")
    contact = "contact" if fields.keys() & {"phone", "email"} else "no contact"
    record("identity", person, source, title, contact)
    phone = outcome(canonical("mobile", getattr(fields.get("phone"), "value", None)), "mobile")
    possible = [(i, row) for i, row in enumerate(lines) if "@" not in row]
    position, value = max(possible, key=lambda item: sum(c.isdecimal() for c in item[1]),
                          default=(-1, ""))
    direction = _direction(value, expected["mobile"])
    record("number", phone, direction)
    probe = getattr(image_contacts, "_rtl_mobile", None)
    if probe and document.pages:
        original = [clean_fa(s).casefold() for s in document.pages[0][:4000].splitlines() if s.strip()]
        candidate = canonical("mobile", probe(original))
        record("order", phone, direction, "candidate", outcome(candidate, "mobile"))
    if phone == "match":
        return
    mail = [i for i, row in enumerate(lines) if "@" in row]
    anchor = ("no address" if not mail else "multiple" if len(mail) > 1 else
              "adjacent" if abs(mail[0] - position) == 1 else "apart")
    label = ("colon" if ":" in value else "mixed" if any(c.isalpha() for c in value)
             else "bare")
    record("adjacency", phone, anchor, label)
    digits = {c.isascii() for c in value if c.isdecimal()}
    alphabet = ("latin" if digits == {True} else "regional" if digits == {False}
                else "mixed" if digits else "none")
    record("script", phone, alphabet, direction)

    global _pixel_seconds
    if _pixel_seconds < 20:
        start = monotonic()
        try:
            record("bands", phone, _geometry(raw))
        except (OSError, ValueError, AttributeError):
            record("bands", phone, "unavailable")
        finally:
            _pixel_seconds += monotonic() - start
    else:
        record("bands", phone, "time cap")

"""Describe contact and work layout problems in the public synthetic development split only."""

import io
import re
import subprocess
import time
import unicodedata
from collections import Counter
from difflib import SequenceMatcher
from importlib.util import find_spec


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


def scan_work(totals, document, expected, canonical):
    from kadr_common.text import clean_fa, normalize_fa
    from kadr_intake import resume_fields as reader

    field = reader.resume_fields(document).get("experience")
    actual = canonical("work", getattr(field, "value", None))
    outcome = "missing" if actual is None else "exact" if actual == expected else "wrong"
    source = "image" if "experience" in document.fields else "text"
    totals["work_outcome"][outcome + " " + source] += 1
    located = False
    if len(document.pages) == 1 and find_spec("kadr_intake.work_block"):
        from kadr_intake.work_block import locate_work_block

        located = bool(locate_work_block(document.pages[0]))
    totals["work_anchor"][outcome + " " + source + (" candidate" if located else " no anchor")] += 1
    if outcome == "exact" or len(expected) != 1:
        return
    row = expected[0]
    keys = ("role", "company", "start", "end")
    if actual:
        if isinstance(actual, list) and len(actual) == 1:
            errors = [key for key, a, b in zip(keys, row, actual[0], strict=True) if a != b]
            totals["work_errors"][" ".join(errors)] += 1
        else:
            totals["work_errors"]["multiple_or_invalid"] += 1

    # This runs after receipt verification. Record only the presence of
    # expected fields, never their contents or OCR lines.
    lines = [clean_fa(line) for page in document.pages for line in page.splitlines() if line.strip()]
    strings = [canonical("name", line) or "" for line in lines]
    missing = [key for key, value in zip(keys, row, strict=True)
               if not any(value in line for line in strings)]
    totals["work_unread"][outcome + " " + (" ".join(missing) or "none")] += 1
    normalized = [normalize_fa(line) for line in lines]
    years = re.compile(r"(?<![0-9])(?:1[34]|19|20)[0-9]{2}(?![0-9])")
    counts = [len(years.findall(line)) for line in normalized]
    date = ("separate" if sum(counts) == 2 and 2 not in counts
            else ("zero", "one", "pair", "many")[min(sum(counts), 3)])
    totals["work_years"][outcome + " " + date] += 1
    labels = (("role", reader._ROLES), ("company", reader._COMPANIES), ("dates", reader._PERIODS))
    work = reader._work_lines(lines)
    for (key, names), value in zip(labels[:2], row[:2], strict=True):
        seen = [canonical("name", text) for line in work if (text := reader._labeled(line, names))]
        if len(seen) == 1:
            state = "match" if seen[0] == value else "conflict"
        elif seen:
            state = "multiple"
        else:
            state = "value_only" if key not in missing else "absent"
        totals["work_labels"][outcome + " " + key + " " + state] += 1
    spans = [normalize_fa(text) for line in work if (text := reader._labeled(line, reader._PERIODS))]
    if len(spans) == 1:
        parts = re.findall("[0-9]+", spans[0])
        state = ("pair" if len(parts) == 2 and all(len(x) == 4 for x in parts) else
                 "fragment" if len(parts) == 2 else "single" if len(parts) == 1 else
                 "none" if not parts else "split")
    else:
        state = "multiple" if spans else "absent"
    totals["work_terms"][outcome + " " + state] += 1
    heading = any(reader._heading(line) in reader._HISTORY_KEYS for line in work)
    absent = [key for key, names in labels if not any(reader._labeled(line, names) for line in work)]
    if not heading:
        absent.append("heading")
    totals["work_absent_labels"][outcome + " " + (" ".join(absent) or "none")] += 1
    if date == "pair":
        line = normalized[counts.index(2)]
        first, second = years.finditer(line)
        middle = line[first.end():second.start()].strip()
        gap = ("none" if not middle else "word" if middle.isalpha() else
               "dash" if len(middle) == 1 and middle in "-‐‑–—−" else "other")
        positions = ("leading" if not line[:first.start()].strip() else
                     "trailing" if not line[second.end():].strip() else "embedded")
        totals["work_date_layout"][outcome + " " + positions + " " + gap] += 1


def pdf_work(totals, document, layout, expected, canonical):
    from kadr_common.text import clean_fa
    from kadr_intake import resume_fields as reader

    def status(text):
        read = document.model_copy(update={"pages": [text], "fields": {}})
        field = reader.resume_fields(read).get("experience")
        work = canonical("work", getattr(field, "value", None))
        return "missing" if work is None else "exact" if work == expected else "wrong"

    plain = document.pages[0]
    outcome = status(plain)
    totals["pdf_work"][outcome + " main " + status(layout) + " layout"] += 1
    if outcome == "exact" or len(expected) != 1:
        return
    for key, page in (("main", plain), ("layout", layout)):
        lines = [clean_fa(s) for s in page.splitlines() if s.strip()]
        text = [canonical("name", s) or "" for s in lines]
        missing = []
        for part, value in zip(("role", "company", "start", "end"), expected[0], strict=True):
            if not any(value in s for s in text):
                missing.append(part + ("_reversed" if any(value[::-1] in s for s in text) else "_lost"))
        totals["pdf_work_text"][key + " " + (" ".join(missing) or "intact")] += 1
        found = reader._work_lines(lines, text_layer=True)
        labels = (("role", reader._ROLES), ("company", reader._COMPANIES), ("dates", reader._PERIODS))
        absent = [name for name, names in labels if not any(reader._labeled(line, names) for line in found)]
        if not any(reader._heading(line) in reader._HISTORY_KEYS for line in found):
            absent.append("heading")
        totals["pdf_work_labels"][key + " " + (" ".join(absent) or "intact")] += 1
        digits = expected[0][2:]
        for raw, row in zip(lines, text, strict=True):
            if any(year in row or year[::-1] in row for year in digits):
                totals["pdf_work_dates"][key + " " + shape(raw)] += 1


def reread_work(totals, labels, inputs, prepared, canonical):
    """Measure bounded alternative readings only after development receipts have been scored."""
    from PIL import Image, ImageOps
    from kadr_common.text import clean_fa
    from kadr_intake import image_resume, resume_fields as reader

    if not find_spec("kadr_intake.work_block") or not find_spec("kadr_common.ocr_scan"):
        return
    from kadr_common.ocr_scan import aligned_scan
    from kadr_intake import work_block

    if find_spec("work_years"):
        from work_years import columns, measure
    else:
        measure = None

    def describe(tag, page, record, expected):
        role, company, start, end = expected[0]
        rows = [clean_fa(line) for line in page.splitlines() if line.strip()]
        text = [canonical("name", line) or "" for line in rows]
        seen = [key for key, value in zip(("role", "company", "start", "end"),
                                           expected[0], strict=True)
                if any(value in line for line in text)]
        signature = " ".join(seen) if len(seen) < 4 else "complete"
        totals["work_visible"][tag + " " + (signature or "none")] += 1
        for field, value in (("role", role), ("company", company)):
            line = next((row for row in text if value in row), None)
            if line:
                side = ("only" if line == value else "suffix" if line.endswith(value)
                        else "prefix" if line.startswith(value) else "embedded")
                marks = ("multiple" if line.count(":") > 1 else "colon" if ":" in line else "none")
                totals["work_placement"][tag + " " + field + " " + side + " " + marks] += 1
                before = line.partition(value)[0].rstrip(":")
                keys = reader._ROLES if field == "role" else reader._COMPANIES
                suffixes = [canonical("name", key) for key in keys]
                if before in suffixes:
                    suffix = "exact"
                elif any(before.endswith(key) for key in suffixes):
                    suffix = "embedded"
                else:
                    suffix = "unreadable"
                prefix = ("email" if "@" in before else "digits" if re.search(r"\d", before)
                          else "column" if ":" in before else "single")
                totals["work_prefix"][tag + " " + field + " " + suffix + " " + prefix] += 1
        spans = [reader._labeled(line, reader._PERIODS) for line in rows]
        chunks = [re.findall(r"[0-9]+", canonical("name", span) or "") for span in spans if span]
        if len(chunks) == 1 and len(chunks[0]) == 2:
            pair = chunks[0]
            state = ("match" if sorted(pair) == [start, end] else
                     "mirrored" if sorted(word[::-1] for word in pair) == [start, end] else
                     "full_conflict" if all(len(x) == 4 for x in pair) else "fragment")
            totals["work_year_direction"][tag + " " + state] += 1
            if state == "full_conflict":
                distance = min(sum(a != b for a, b in zip(start + end, x + y, strict=True))
                               for x, y in (pair, pair[::-1]))
                valid = all(re.fullmatch(r"(?:1[34]|19|20)\d{2}", x) for x in pair)
                category = "plausible" if valid else "out_of_range"
                totals["work_year_changes"][tag + " " + category + " " + str(distance)] += 1
        parsed = record.model_copy(update={"pages": [page], "fields": {}})
        field = reader.resume_fields(parsed).get("experience")
        work = canonical("work", getattr(field, "value", None))
        result = "missing" if work is None else "exact" if work == expected else "wrong"
        totals["work_reread"][tag + " " + result] += 1
        lines = work_block._lines(page)
        fields = {}
        for key, names in (("role", reader._ROLES), ("company", reader._COMPANIES),
                           ("dates", reader._PERIODS)):
            values = [val for line in lines if (val := reader._labeled(line, names))]
            if len(values) == 1:
                fields[key] = (reader._period(values[0]) if key == "dates"
                               else canonical("name", values[0]))
        return fields

    def agreement(reads, expected):
        role, employer, start, end = expected[0]
        for tag, modes in (("sparse", ("original", "full11")),
                           ("full", ("original", "full6", "full11")),
                           ("crop", ("original", "block6", "block11"))):
            if not all(mode in reads for mode in modes):
                continue
            absent = []
            wrong = []
            for key, truth in (("role", role), ("company", employer), ("dates", (start, end))):
                votes = Counter(reads[mode].get(key) for mode in modes)
                choices = [value for value, count in votes.items() if value and count >= 2]
                if not choices:
                    absent.append(key)
                elif choices != [truth]:
                    wrong.append(key)
            state = " wrong " + " ".join(wrong) if wrong else ""
            gap = " missing " + " ".join(absent) if absent else ""
            totals["work_repeated"][tag + (state + gap or " exact")] += 1

    started = time.monotonic()
    deadline = started + 73
    column_seconds = 0
    for path, item in prepared.items():
        if not path.endswith(".jpg") or not hasattr(item, "document"):
            continue
        if time.monotonic() >= deadline:
            totals["work_budget"]["cutoff"] += 1
            break
        doc = item.document
        expected = labels[path]["work"]
        if len(doc.pages) != 1 or len(expected) != 1:
            continue
        actual = reader.resume_fields(doc).get("experience")
        if canonical("work", getattr(actual, "value", None)) == expected:
            continue
        totals["work_budget"]["scans"] += 1
        page = doc.pages[0]
        reads = {"original": describe("original", page, doc, expected)}
        block = work_block.locate_work_block(page)
        try:
            with Image.open(io.BytesIO(inputs[path]), formats=["JPEG"]) as image:
                if image.width * image.height > 10000000 or max(image.size) > 6000:
                    continue
                gray = aligned_scan(image) or image.convert("L")
            if measure is not None:
                observed = measure(totals, gray, expected, page, canonical, deadline)
                if observed and column_seconds < 30:
                    begin = time.monotonic()
                    try:
                        columns(totals, gray, observed, expected, page, canonical,
                                begin + 30 - column_seconds)
                    finally:
                        spent = time.monotonic() - begin
                        column_seconds += spent
                        deadline += spent
            frame = gray.point(lambda value: 255 if value < 120 else 0).getbbox()
            crop = work_block._crop(gray, block) if block else None
            if block:
                totals["work_budget"]["crop" if crop is not None else "geometry_rejected"] += 1
            if not frame:
                continue
            whole = ImageOps.expand(gray.crop(frame), border=16, fill=255)
            for tag, region, mode in (("block6", crop, "6"), ("block11", crop, "11"),
                                      ("full6", whole, "6"), ("full11", whole, "11")):
                if time.monotonic() >= deadline:
                    break
                if region is None or region.width * region.height > 3600000:
                    continue
                pixels = io.BytesIO()
                region.save(pixels, format="PNG", compress_level=1)
                fresh = image_resume._read(pixels.getvalue(), mode)
                reads[tag] = describe(tag, fresh, doc, expected)
                if block and region is crop:
                    candidate = work_block._confirmed(fresh, block, "")
                    matches = candidate and canonical("work", [candidate[1]]) == expected
                    state = "exact" if matches else "wrong" if candidate else "rejected"
                    totals["work_confirmation"][tag + " " + state] += 1
            agreement(reads, expected)
        except (ValueError, OSError, subprocess.SubprocessError):
            totals["work_budget"]["unreadable"] += 1
    totals["work_budget"]["elapsed_ms"] = round((time.monotonic() - started - column_seconds) * 1000)
    totals["work_columns"]["elapsed_ms"] = round(column_seconds * 1000)


def collect(labels, inputs, prepared, canonical):
    from kadr_platform.services import documents
    import scan_contacts

    totals = {key: Counter() for key in (
        "email_errors", "pdf_reader_email", "pdf_reader_phone", "missed_pdf_phone_lines",
        "email_lines", "missed_layout_phone_lines", "scan_contact", "pdf_direction",
        "work_outcome", "work_errors", "work_unread", "work_years",
        "work_absent_labels", "work_date_layout", "work_anchor", "work_labels", "work_terms",
        "pdf_groups", "pdf_work", "pdf_work_text", "pdf_work_labels", "pdf_work_dates",
        "work_visible", "work_placement", "work_reread", "work_confirmation",
        "work_year_direction", "work_budget",
        "work_prefix", "work_year_changes", "work_glyphs", "work_repeated", "work_glyph_context",
        "work_bands", "work_columns", "work_column_records",
        "work_values", "work_value_records", "work_extra_masks",
    )}
    for path, item in prepared.items():
        if not hasattr(item, "document"):
            if path.endswith(".jpg"):
                totals["work_outcome"]["no_document"] += 1
            continue
        fields = item.document.fields
        correct = labels[path]
        if path.endswith(".jpg"):
            scan_work(totals, item.document, correct["work"], canonical)
            scan_contacts.analyze(totals, item.document, inputs[path], correct, canonical)
            for field in ("email", "phone"):
                key = "mobile" if field == "phone" else field
                found = canonical(key, getattr(fields.get(field), "value", None))
                totals["scan_contact"][field + " " + compare(correct[key], found)] += 1
            continue
        if not path.endswith(".pdf"):
            continue
        plain = item.document.pages[0]
        layout = documents._layout_text(inputs[path], 0)
        pdf_work(totals, item.document, layout, correct["work"], canonical)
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
                        blocks = re.findall(r"\d+", line)
                        forms = [("groups", "".join(reversed(blocks))),
                                 ("glyphs", "".join(part[::-1] for part in blocks))]
                        matches = [tag for tag, value in forms if local in "".join(
                            str(unicodedata.decimal(c)) for c in value)]
                        totals["pdf_groups"][key + " " + order + " " + "+".join(matches)] += 1
    reread_work(totals, labels, inputs, prepared, canonical)
    if find_spec("kadr_intake.work_block") and find_spec("kadr_common.ocr_scan"):
        from ocr_models import compare as compare_readers

        totals["work_best"] = Counter(compare_readers(labels, inputs, prepared, canonical))
    return {k: dict(v.most_common(None if k.startswith("work_") else 24)) for k, v in totals.items()}

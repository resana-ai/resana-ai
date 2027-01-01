"""Post-score development comparison. Return only aggregate field and pair outcomes."""

from collections import Counter
from io import BytesIO
from pathlib import Path
from time import monotonic

from PIL import Image

from kadr_common.ocr_scan import aligned_scan
from kadr_intake import printed_job as job
from kadr_intake import printed_rows as rows
from kadr_intake import printed_years as years
from kadr_intake import resume_fields as fields
from kadr_intake.ocr import read_cells
from form_survey import _tile


NAMES = ("title", "company")
ALIASES = {
    job._heading(word): key
    for key, words in job._FIELDS.items() for word in words
}


def _dividers(row, cutoff):
    """Retain ambiguous colon candidates instead of guessing a column by sequence."""
    mask = row.point(lambda level: 255 if level < cutoff else 0)
    candidates = []
    for left, right in list(rows._runs(mask.getprojection()[0]))[1:-1]:
        h = row.height
        if right - left > 0.3 * h or min(left, row.width - right) < 0.55 * h:
            continue
        dots = list(rows._runs(mask.crop((left, 0, right, h)).getprojection()[1]))
        if len(dots) != 2 or any(b - a > 0.24 * h for a, b in dots):
            continue
        if 0.3 <= (dots[1][1] - dots[0][0]) / h <= 0.8:
            candidates.append((left, right))
    return candidates


def _parts(row):
    if pair := rows.split_rtl(row):
        return "original", pair
    if not 10 <= row.height <= 100 or not 2 * row.height <= row.width <= 1900:
        return "dimensions", None
    low, high = (_dividers(row, t) for t in (120, 155))
    stable = [
        (min(a, c), max(b, d)) for a, b in low for c, d in high
        if abs(a - c) <= 2 and abs(b - d) <= 2
    ]
    if not stable:
        return "unstable" if low or high else "no divider", None
    if len(stable) > 4:
        return "many dividers", None
    usable = []
    for left, right in stable:
        label, value = row.crop((right, 0, row.width, row.height)), row.crop((0, 0, left, row.height))
        pieces = []
        for side in (label, value):
            box = side.point(lambda px: 255 if px < 155 else 0).getbbox()
            if not box or box[3] - box[1] < 0.45 * row.height:
                break
            pieces.append(side.crop(box))
        if len(pieces) == 2 and job._ink_label(pieces[0]):
            usable.append(pieces)
    if len(usable) == 1:
        return "unique visual label", usable[0]
    return "no unique visual label", None


def _read_pair(crops):
    """Two passes at most. Keep whole-row and isolated votes separate."""
    results = [[], []]
    geometries = [_parts(crop) for crop in crops]
    for detail in (False, True):
        views = rows.cell_views(crops, detail=detail)
        if not views:
            return None
        for i, (kind, pair) in enumerate(geometries):
            if kind != "unique visual label":
                continue
            if detail:
                scales = [(2.5, False), (3, False)]
            else:
                scales = [(1, False), (1.5, False), (2, False), (1, True), (2, True)]
                views.extend((i, "label", _tile(pair[0], scale, False)) for scale in (1, 1.5, 2))
            views.extend((i, "value", _tile(pair[1], scale, binary)) for scale, binary in scales)
        answers = read_cells([tile for _, _, tile in views])
        if len(answers) != len(views):
            return None
        for (i, tag, _), answer in zip(views, answers, strict=True):
            text = job._lines(answer)
            if len(text) == 1:
                results[i].append((tag, text[0]))
    return list(zip(geometries, results, strict=True))


def _leader(votes):
    top = votes.most_common(2)
    if not top or top[0][1] < 2 or len(top) == 2 and top[1][1] >= top[0][1]:
        return ""
    return top[0][0]


def _field(pair, answers):
    labels, whole, values = Counter(), Counter(), Counter()
    words = {}
    tagged = bool(pair and (visual := job._ink_label(pair[0])))
    if tagged:
        labels[visual] += 1
    for kind, line in answers:
        if job._heading(line) in job._OTHER_KEYS | job._HISTORY_KEYS or job._labeled(line, job._PERIODS):
            return "other section", None
        if kind == "label":
            if key := ALIASES.get(job._heading(line)):
                labels[key] += 1
        elif kind == "row":
            frame = job._frame([line])
            if frame is None or len(frame) > 1:
                return "conflicting labels", None
            for key, value in frame.items():
                labels[key] += 1
                if word := job._word(value):
                    whole[word] += 1
                    words.setdefault(word, value)
        elif word := job._word(line):
            values[word] += 1
            words[word] = line
    if not labels:
        reason = "unlabelled value" if _leader(values) else "unlabelled"
        return reason, None
    if len(labels) != 1:
        return "conflicting labels", None
    key = next(iter(labels))
    a, b = _leader(whole), _leader(values)
    if a and b and a != b:
        return key + " disagreement", None
    proposal = a or b
    if not proposal or len(words) > 12:
        return key + (" single or tied" if words else " empty"), None
    mode = "both" if a and b else "whole" if a else "isolated"
    paired = bool(a and b and labels[key] >= 2)
    strongest = max((v for k, v in (whole + values).items() if k != proposal), default=0)
    repeated = paired and whole[proposal] + values[proposal] >= 2 * strongest + 1
    if not repeated and not whole[proposal] and labels[key] < 2:
        mode = "isolated weak label"
    return key + " " + mode, (key, words[proposal], repeated, pair[1] if pair else None)


def _advantage(tile, proposed, old):
    if tile is None or not job._word(old):
        return "unmeasured"
    match = rows.lettering(tile, proposed)
    rival = rows.lettering(tile, old)
    if match is None or rival is None:
        return "unmeasured"
    if match < 0.34 and rival > match + 0.04:
        return "new"
    if rival < 0.34 and match > rival + 0.04:
        return "old"
    return "inconclusive"


def _probe(gray, text):
    period = years.printed_period(gray)
    if not period:
        return "no stable period", None
    band, dates = period
    crops = rows.above_period(gray, band)
    if len(crops) < 2:
        return "no rows", None
    results = _read_pair(crops[-2:])
    if not results:
        return "no OCR batch", None
    chosen = {}
    reasons = []
    for (geometry, pair), lines in results:
        reason, candidate = _field(pair, lines)
        reasons.append(geometry + " / " + reason)
        if candidate:
            key, value, strong, tile = candidate
            if key in chosen:
                return "repeated label", None
            chosen[key] = (value, strong, tile)
    lines = job._lines(text)
    source = job._frame(lines)
    if source is None:
        gate = "multiple"
    elif not job._scope(text):
        gate = "outside scope"
    elif not job._consistent(lines, dates):
        gate = "dates differ"
    elif not any(job._heading(s) in job._HISTORY_KEYS or job._labeled(s, job._PERIODS) for s in lines):
        gate = "no text anchor"
    elif any(job._word(source.get(k, "")) not in ("", job._word(value))
             for k, (value, _, _) in chosen.items()):
        gate = "page conflict"
    else:
        gate = "text gates agree"
    return "read", (reasons, chosen, dates, gate)


def _count(stats, probe, saved, expected, canonical):
    actual = canonical("work", saved.value) if saved else None
    before = "missing" if not saved else "right" if actual == expected else "wrong"
    source = "image" if saved and saved.source else "text"
    baseline = before + " " + source if saved else before
    status, result = probe
    stats["coverage"][baseline + " / " + status] += 1
    if not result or len(expected) != 1:
        return
    reasons, chosen, dates, gate = result
    for position, reason in enumerate(reasons):
        stats["rows"][f"{before} / {position} / {reason}"] += 1
    truth = expected[0]
    verdicts = []
    for i, key in enumerate(NAMES):
        previous = actual[0][i] if actual and len(actual) == 1 else None
        old = "none" if previous is None else "right" if previous == truth[i] else "wrong"
        if key not in chosen:
            stats["terms"][f"{key} {old} -> absent"] += 1
            verdicts.append("absent")
            continue
        value, strong, tile = chosen[key]
        predicted = canonical("name", value)
        outcome = "right" if predicted == truth[i] else "wrong"
        support = "joint" if strong else "partial"
        stats["terms"][f"{key} {old} -> {outcome} {support}"] += 1
        verdicts.append(outcome)
        if previous and predicted != previous:
            observed = saved.value[0].get(key, "")
            winner = _advantage(tile, value, observed) if isinstance(observed, str) else "unmeasured"
            stats["conflict"][f"{key} {old} -> {outcome} {support} ink {winner}"] += 1
    pair = "/".join(verdicts)
    strength = "joint" if len(chosen) == 2 and all(v[1] for v in chosen.values()) else "partial"
    calendar = "exact" if dates == tuple(truth[2:]) else "wrong"
    stats["pairs"][f"{before} / {pair} / {strength} / {gate} / period {calendar}"] += 1


def report(inputs, parsed, labels, canonical):
    if Path("/work/job/sample").read_text().strip() != "development":
        raise ValueError("Development comparisons only")
    started = monotonic()
    stats = {group: Counter() for group in ("coverage", "rows", "terms", "conflict", "pairs")}
    count = 0
    for path, item in parsed.items():
        if not path.endswith(".jpg") or not hasattr(item, "document"):
            continue
        if monotonic() - started >= 115 or count >= 100:
            stats["coverage"]["budget exhausted"] += 1
            break
        count += 1
        doc = item.document
        if len(doc.pages) != 1:
            stats["coverage"]["unsupported page count"] += 1
            continue
        with Image.open(BytesIO(inputs[path]), formats=["JPEG"]) as scan:
            if max(scan.size) > 6000 or scan.width * scan.height > 10_000_000:
                stats["coverage"]["oversize"] += 1
                continue
            gray = aligned_scan(scan) or scan.convert("L")
        probe = _probe(gray, doc.pages[0])
        saved = fields.resume_fields(doc).get("experience")
        _count(stats, probe, saved, labels[path]["work"], canonical)
    return {
        "scans": count, "elapsed_ms": round((monotonic() - started) * 1000),
        **{k: dict(v.most_common()) for k, v in stats.items()},
    }

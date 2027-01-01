"""Post-score evaluation of calendar evidence in the public development images."""

import time
from pathlib import Path

from kadr_common.text import clean_fa, to_ascii_digits
from kadr_intake import image_contacts as glyphs
from kadr_intake.resume_fields import _COMPANIES, _PERIODS, _ROLES, _labeled, _period


FONT_DIR = Path("/usr/share/fonts/truetype")
ARABIC_FONTS = tuple(
    path for family in ("NotoSansArabic", "NotoNaskhArabic", "NotoKufiArabic")
    if (path := FONT_DIR / "noto" / (family + "-Regular.ttf")).is_file()
)


def _groups(row):
    columns = list(glyphs._runs(row.getprojection()[0]))
    if not 9 <= len(columns) <= 100:
        return
    # Printed date ranges may precede or follow a label. The separator
    # may be a single dash or connected letters and dots.
    for gap in (1, 2, 3):
        count = 8 + gap
        if len(columns) < count:
            return
        for offset in dict.fromkeys((0, len(columns) - count)):
            span = columns[offset:offset + count]
            raw = []
            for left, right in span[:4] + span[-4:]:
                cell = row.crop((left, 0, right, row.height))
                raw.append(cell.crop(cell.getbbox()))
            height = max(g.height for g in raw)
            if not 10 <= height <= 75 or min(raw[0].height, raw[4].height) < 0.7 * height:
                continue
            if any(c.width > 1.2 * height for c in raw):
                continue
            if not 0.55 * height <= span[-4][0] - span[3][1] <= 5 * height:
                continue
            if any(not 1.1 * height <= group[-1][1] - group[0][0] <= 5.3 * height
                   for group in (span[:4], span[-4:])):
                continue
            if any(group[i + 1][0] - group[i][1] > 0.65 * height
                   for group in (span[:4], span[-4:]) for i in range(3)):
                continue
            yield raw, height


def _read(tiles, height, model):
    if not model:
        return None
    digits = []
    errors = []
    for index, tile in enumerate(tiles):
        value, error, margin = glyphs._nearest(tile, model)
        if error > 0.34 or margin < 0.06:
            return None
        if (tile.height < 0.7 * height) != (value in "۰٠"):
            return None
        digit = to_ascii_digits(value)
        if index in (0, 4) and digit not in "12":
            return None
        digits.append(digit)
        errors.append(error)
    if sum(errors) / 8 > 0.19:
        return None
    pair = _period(f"{''.join(digits[:4])} to {''.join(digits[4:])}")
    if not pair or pair[0] == pair[1]:
        return None
    strict = max(errors) <= 0.28 and sum(errors) / 8 <= 0.16
    return pair, strict


def _read_page(gray, cutoff, deadline):
    mask = gray.point(lambda level: 255 if level < cutoff else 0)
    years = set()
    strict = set()
    seen = 0
    for number, (top, bottom) in enumerate(
        glyphs._runs(mask.getprojection()[1], max(3, mask.height // 245))
    ):
        if number >= 40 or seen >= 25 or time.monotonic() >= deadline:
            break
        if not 10 <= bottom - top <= 115:
            continue
        row = mask.crop((0, top, mask.width, bottom))
        for tiles, height in _groups(row):
            seen += 1
            for chars in ("0123456789", "۰۱۲۳۴۵۶۷۸۹", "٠١٢٣٤٥٦٧٨٩"):
                if time.monotonic() >= deadline:
                    return None
                models = list(glyphs._alphabets(chars))
                fonts = glyphs._SYSTEM_FONTS + (() if chars.isascii() else ARABIC_FONTS)
                for font in fonts:
                    models.extend(glyphs._scaled_digits(font, chars, height))
                for model in models:
                    found = _read(tiles, height, model)
                    if found:
                        pair, clear = found
                        years.add(pair)
                        if clear:
                            strict.add(pair)
    if time.monotonic() >= deadline:
        return None
    return bool(seen), years, strict


def measure(totals, gray, expected, original, canonical, deadline):
    """Count outcomes only. No recognized or expected strings leave this function."""
    if len(expected) != 1 or time.monotonic() >= deadline:
        return
    started = time.monotonic()
    first = _read_page(gray, 120, deadline)
    if not first:
        totals["work_glyphs"]["budget"] += 1
        return
    second = _read_page(gray, 155, deadline)
    if not second:
        totals["work_glyphs"]["budget"] += 1
        return
    totals["work_glyphs"]["elapsed_ms"] += round((time.monotonic() - started) * 1000)
    text = " ".join(canonical("name", line) or "" for line in original.splitlines())
    role, employer, start, end = expected[0]
    anchored = "visible" if role in text and employer in text else "incomplete"
    totals["work_glyphs"]["measured " + anchored] += 1
    if first[0] or second[0]:
        totals["work_glyphs"]["geometry " + anchored] += 1
    for index, tag in ((1, "contact_rules"), (2, "calendar_rules")):
        union = first[index] | second[index]
        if len(union) > 1:
            result = "conflict"
        elif not union:
            result = "missing"
        else:
            evidence = "repeated" if first[index] == second[index] else "single"
            result = evidence + (" exact" if (start, end) in union else " wrong")
        totals["work_glyphs"][f"{anchored} {tag} {result}"] += 1
    rows = [clean_fa(line) for line in original.splitlines() if line.strip()]
    labels = []
    for key, names in (("role", _ROLES), ("company", _COMPANIES), ("years", _PERIODS)):
        if any(_labeled(row, names) for row in rows):
            labels.append(key)
    years = ("present" if start in text and end in text else "incomplete")
    repeat = ("exact" if first[2] == second[2] == {(start, end)} else "unconfirmed")
    totals["work_glyph_context"][f"{anchored} dates_{years} {repeat} " + " ".join(labels)] += 1

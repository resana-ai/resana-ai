"""Post-score evaluation of calendar evidence in the public development images."""

import io
import time
from collections import Counter
from pathlib import Path

from PIL import Image, ImageOps

from kadr_common.text import clean_fa, to_ascii_digits
from kadr_intake import image_contacts as glyphs
from kadr_intake import image_resume, work_block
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
            yield raw, height, span[0][0], span[-1][1]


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
    positions = set()
    seen = 0
    for number, (top, bottom) in enumerate(
        glyphs._runs(mask.getprojection()[1], max(3, mask.height // 245))
    ):
        if number >= 40 or seen >= 25 or time.monotonic() >= deadline:
            break
        if not 10 <= bottom - top <= 115:
            continue
        row = mask.crop((0, top, mask.width, bottom))
        for tiles, height, left, right in _groups(row):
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
                            positions.add((left, top, right, bottom))
    if time.monotonic() >= deadline:
        return None
    return bool(seen), years, strict, positions


def _regions(gray, band):
    left, top, right, bottom = band
    height = bottom - top
    mask = gray.point(lambda px: 255 if px < 120 else 0)
    above = [
        (a, b) for a, b in glyphs._runs(mask.getprojection()[1], max(3, mask.height // 245))
        if b <= top and top - b <= 12 * height and 0.38 * height <= b - a <= 2.4 * height
    ]
    if len(above) < 2:
        return []
    areas = []
    for a, b in above[-2:]:
        row = mask.crop((0, a, mask.width, b))
        groups = list(glyphs._runs(row.getprojection()[0], max(height, mask.width // 35)))
        choices = [(x, y) for x, y in groups if x < right and y > left]
        if len(choices) != 1:
            return []
        x, y = choices[0]
        if not 45 <= y - x <= 1900 or b - a > 115:
            return []
        areas.append(gray.crop((x, a, y, b)))
    return areas


def _bands(totals, gray, band, expected, original, canonical, deadline):
    started = time.monotonic()
    regions = _regions(gray, band)
    if len(regions) != 2:
        totals["work_bands"]["geometry_rejected"] += 1
        return
    rows = {}
    for mode, scale in (("7", 1), ("6", 1.5)):
        texts = []
        for region in regions:
            if time.monotonic() >= deadline:
                totals["work_bands"]["budget"] += 1
                return
            if scale != 1:
                size = (round(region.width * scale), round(region.height * scale))
                region = region.resize(size, Image.Resampling.LANCZOS)
            pixels = io.BytesIO()
            ImageOps.expand(region, border=18, fill=255).save(pixels, format="PNG")
            lines = work_block._lines(image_resume._read(pixels.getvalue(), mode))
            if len(lines) == 1:
                texts.append(lines[0])
        rows[mode] = texts
    totals["work_bands"]["elapsed_ms"] += round((time.monotonic() - started) * 1000)
    rows["original"] = work_block._lines(original)
    confirmed = []
    agreements = []
    for key, names, truth in (("role", _ROLES, expected[0]), ("company", _COMPANIES, expected[1])):
        guesses = {}
        for mode, texts in rows.items():
            found = [canonical("name", label) for text in texts if (label := _labeled(text, names))]
            if len(found) == 1:
                guesses[mode] = found[0]
                state = "exact" if found[0] == truth else "wrong"
            else:
                present = any(truth in (canonical("name", text) or "") for text in texts)
                state = "value_only" if present else "missing"
            totals["work_bands"][mode + " " + key + " " + state] += 1
        pair = (guesses.get("6") and guesses.get("6") == guesses.get("7"))
        confirmed.append("exact" if pair and guesses["6"] == truth else "wrong" if pair else "missing")
        winners = [v for v in set(guesses.values()) if list(guesses.values()).count(v) >= 2]
        agreements.append("exact" if winners == [truth] else "wrong" if winners else "missing")
    totals["work_bands"]["bands " + " ".join(confirmed)] += 1
    totals["work_bands"]["agreement " + " ".join(agreements)] += 1


def _panel(gray, band):
    """Separate sidebars before measuring row positions and line heights."""
    left, top, right, bottom = band
    height = bottom - top
    y = max(0, top - 13 * height)
    mask = gray.crop((0, y, gray.width, min(gray.height, bottom + 5 * height)))
    mask = mask.point(lambda level: 255 if level < 125 else 0)
    weights = mask.resize((1, mask.height), Image.Resampling.BOX).tobytes()
    for a, b in glyphs._runs([int(v > 125) for v in weights]):
        if b - a <= height // 4:
            mask.paste(0, (0, a, mask.width, b))
    groups = list(glyphs._runs(mask.getprojection()[0], max(12, height // 2)))
    columns = [(a, b) for a, b in groups if a <= left + 3 and b >= right - 3]
    if len(columns) != 1:
        return []
    start, end = columns[0]
    if end - start < 5 * height:
        return []
    ink = mask.crop((start, 0, end, top - y))
    rows = [(a, b) for a, b in glyphs._runs(ink.getprojection()[1], max(3, height // 5))
            if 0.38 * height <= b - a <= 2.4 * height and b - a <= 120]
    parts = []
    for a, b in rows[-3:]:
        box = ink.crop((0, a, ink.width, b)).getbbox()
        if not box or not 35 <= box[2] - box[0] <= 1900:
            return []
        parts.append(gray.crop((start + box[0], y + a, start + box[2], y + b)))
    return parts


def _read_panel(parts, mode, variant, deadline):
    if time.monotonic() >= deadline:
        return []
    rows = []
    for part in parts:
        if variant:
            part = ImageOps.autocontrast(part)
            size = round(part.width * 1.5), round(part.height * 1.5)
            part = part.resize(size, Image.Resampling.LANCZOS)
        rows.append(part)
    width = max(row.width for row in rows) + 36
    height = sum(row.height + 20 for row in rows) + 16
    if width * height > 1600000:
        return []
    panel = Image.new("L", (width, height), 255)
    top = 18
    for row in rows:
        panel.paste(row, (width - row.width - 18, top))
        top += row.height + 20
    pixels = io.BytesIO()
    panel.save(pixels, format="PNG", compress_level=1)
    text = work_block._lines(image_resume._read(pixels.getvalue(), mode))
    return text if len(parts) != 1 or len(text) == 1 else []


def _agreement(rows, names, canonical, allow_suffix):
    explicit = Counter()
    suffixes = Counter()
    for lines in rows:
        marked = []
        possible = set()
        for line in lines:
            if line.count(":") != 1:
                continue
            value = _labeled(line, names)
            if value:
                marked.append(canonical("name", value))
            elif allow_suffix and not _labeled(line, _ROLES | _COMPANIES | _PERIODS):
                possible.add(canonical("name", line.partition(":")[2]))
        if len(marked) == 1:
            explicit[marked[0]] += 1
        elif not marked:
            suffixes.update(possible)
    choices = [v for v, n in explicit.items() if v and n + suffixes[v] >= 2]
    return choices[0] if len(choices) == 1 else None


def columns(totals, gray, observation, expected, original, canonical, deadline):
    """Compare bounded diagnostic readings independently of the timed product path."""
    band, dates, strength = observation
    values = work_block._lines(original)
    original_dates = [_period(value) for line in values if (value := _labeled(line, _PERIODS))]
    known = [date for date in original_dates if date]
    if known == [dates]:
        source = "confirmed"
    elif known:
        source = "conflict"
    else:
        source = "unclear"
    totals["work_columns"][f"evidence {strength} {source}"] += 1
    parts = _panel(gray, band)
    if len(parts) < 2:
        totals["work_columns"]["geometry_rejected"] += 1
        return
    panel = _read_panel(parts, "6", False, deadline)
    sparse = _read_panel(parts, "11", True, deadline)
    single = [_read_panel([part], "7", False, deadline) for part in parts[-2:]]
    bigger = [_read_panel([part], "7", True, deadline) for part in parts[-2:]]
    if time.monotonic() >= deadline:
        totals["work_columns"]["cutoff"] += 1
        return
    totals["work_columns"]["measured"] += 1
    original_rows = [values]
    block_rows = [panel, sparse]
    individual = [single[0] + single[1], bigger[0] + bigger[1]]
    variants = {
        "panel": original_rows + block_rows,
        "single": original_rows + individual,
        "four": original_rows + block_rows + [individual[0]],
        "six": original_rows + block_rows + individual,
    }
    for tag, reads in variants.items():
        for suffix in (False, True):
            state = []
            for truth, labels in zip(expected[0][:2], (_ROLES, _COMPANIES), strict=True):
                result = _agreement(reads, labels, canonical, suffix)
                state.append("exact" if result == truth else "wrong" if result else "missing")
            category = " ".join(state)
            if dates != expected[0][2:]:
                category += " wrong_calendar"
            variant = tag + ("_suffix" if suffix else "")
            totals["work_columns"][variant + " " + category] += 1
            if "missing" not in state:
                totals["work_column_records"][f"{variant} {strength} {source} {category}"] += 1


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
    if (first[2] and first[2] == second[2] and len(first[2]) == 1
            and len(first[3]) == len(second[3]) == 1):
        a, b = next(iter(first[3])), next(iter(second[3]))
        if all(abs(x - y) <= 3 for x, y in zip(a, b, strict=True)):
            _bands(totals, gray, b, expected[0], original, canonical, deadline)
            return b, next(iter(first[2])), "both"
    elif len(first[2] | second[2]) == 1 and len(first[3] | second[3]) == 1:
        return next(iter(first[3] | second[3])), next(iter(first[2] | second[2])), "single"

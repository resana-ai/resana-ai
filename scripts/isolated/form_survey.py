"""Bounded development diagnostics for labelled experience rows. Emit counts only."""

from collections import Counter
from io import BytesIO
from pathlib import Path
import subprocess
from time import monotonic

from PIL import Image, ImageOps
from kadr_common.ocr_scan import aligned_scan
from kadr_intake import printed_job as job
from kadr_intake import printed_rows as rows
from kadr_intake import printed_years as years
from kadr_intake import resume_fields as fields


def _tile(crop, scale, binary):
    if binary:
        crop = crop.point(lambda x: 255 if x > 150 else 0)
    if scale != 1:
        crop = ImageOps.autocontrast(crop)
        crop = crop.resize((round(crop.width * scale), round(crop.height * scale)), Image.Resampling.LANCZOS)
    return ImageOps.expand(crop, 18, fill=255)


def _batch(tiles, totals):
    """Only re-encode known grayscale tiles from the isolated synthetic scans."""
    if not tiles or len(tiles) > 40 or sum(t.width * t.height for t in tiles) > 7000000:
        totals["size"] += 1
        return []
    data = BytesIO()
    tiles[0].save(data, format="TIFF", save_all=True, append_images=tiles[1:])
    result = subprocess.run(
        ["/usr/bin/tesseract", "stdin", "stdout", "-l", "fas", "--psm", "7"],
        input=data.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        env={"LANG": "C.UTF-8", "OMP_THREAD_LIMIT": "1"}, timeout=6,
    )
    pages = result.stdout.decode(errors="replace").split("\f")
    if len(pages) == len(tiles) + 1 and not pages[-1].strip():
        pages.pop()
    if result.returncode or len(pages) != len(tiles):
        totals[f"bad pages {len(pages)} of {len(tiles)}"] += 1
        return []
    totals["tiles"] += len(tiles)
    return [text[0] if len(text := job._lines(x)) == 1 else "" for x in pages]


def _measure(gray, text, totals):
    hits = []
    for cutoff in (120, 155, 180, 90, 200):
        try:
            hit = years._find(gray, cutoff)
        except getattr(years, "_InconclusiveMaskError", ArithmeticError):
            totals["ambiguous mask"] += 1
            return
        if hit:
            hits.append(hit)
        if len(hits) == 2:
            break
    if not hits:
        totals["no dates"] += 1
        return
    if len({dates for _, dates in hits}) > 1:
        totals["conflicting dates"] += 1
        return
    band, dates = hits[-1]
    crops = rows.above_period(gray, band)
    if len(crops) < 2:
        totals["no frames"] += 1
        return
    original = job._lines(text)
    evidence = [str(len(hits)), "scoped" if job._scope(text) else "unscoped",
                "consistent" if job._consistent(original, dates) else "conflict"]
    fields_by_key = {key: Counter() for key in job._FIELDS}
    assigned = []
    cropped = []
    for n, part in enumerate(crops[-2:]):
        specs = [(n, "row", part)]
        if pair := rows.split_rtl(part):
            specs.extend([(n, "label", pair[0]), (n, "value", pair[1])])
        for row, kind, piece in specs:
            for scale, binary in ((1, False), (1.5, False), (2, False), (1, True), (2, True)):
                if kind == "label" and binary:
                    continue
                cropped.append((row, kind, _tile(piece, scale, binary)))
    if len(crops) == 3:
        cropped.append((-1, "heading", _tile(crops[0], 1, False)))
        cropped.append((-1, "heading", _tile(crops[0], 1.5, False)))
    started = monotonic()
    output = _batch([piece for _, _, piece in cropped], totals)
    totals["ocr_ms"] += round((monotonic() - started) * 1000)
    if not output:
        return
    observed = [(n, kind, line) for (n, kind, _), line in zip(cropped, output, strict=True) if line]
    described = any(job._heading(line) in job._HISTORY_KEYS for line in original) or any(
        kind == "heading" and job._heading(line) in job._HISTORY_KEYS for n, kind, line in observed)
    period = any(job._labeled(line, job._PERIODS) for line in original)
    evidence.append("heading" if described else "period" if period else "unmarked")
    for key, labels in job._FIELDS.items():
        for line in original:
            if word := job._word(job._labeled(line, labels)):
                fields_by_key[key][word] += 1
    for row in (0, 1):
        votes = Counter()
        for n, kind, line in observed:
            if n != row:
                continue
            for key, labels in job._FIELDS.items():
                value = job._labeled(line, labels)
                if (kind == "label" and line in labels) or (kind == "row" and value):
                    votes[key] += 1
                    if word := job._word(value):
                        fields_by_key[key][word] += 1
        if len(votes) != 1:
            continue
        key = next(iter(votes))
        assigned.append(key)
        for n, kind, line in observed:
            if n == row and kind == "value" and (word := job._word(line)):
                fields_by_key[key][word] += 1
    evidence.append("both" if len(set(assigned)) == 2 else "partial")
    return evidence, dates, fields_by_key



def _decisions(gray, text, expected, canonical, totals):
    """Trace rejections after scoring. Only store aggregate outcomes, without applicant values."""
    from kadr_intake import image_resume as resume

    source = job._lines(text)
    key = "missing "
    def event(name):
        totals[key + name] += 1

    if not source:
        event("no lines")
        return
    given = job._YEAR.findall(job.normalize_fa(text))
    if len(given) == 1 and resume._year_row(text, partial=True):
        event("one year path")
    candidate = years.printed_period(gray)
    if not candidate:
        event("no stable period")
        return
    band, dates = candidate
    if len(crops := rows.above_period(gray, band)) < 2:
        event("no aligned rows")
        return
    if not job._scope(text):
        event("no scope")
    if not job._consistent(source, dates):
        source_pairs = [known for line in source if (known := job._period(job._labeled(line, job._PERIODS) or line))]
        for line in source:
            normalized = job.normalize_fa(line)
            others = [year for year in job._YEAR.findall(normalized) if year not in dates]
            if not others:
                continue
            source_kind = ("period" if job._labeled(line, job._PERIODS)
                           else "contact" if "@" in normalized
                           else "interval" if any(sep in normalized for sep in ("تا", "-", "لغایت"))
                           else "row" if ":" in normalized else "isolated")
            wrong = min(sum(a != b for a, b in zip(year, date)) for year in others for date in dates)
            places = sum(c.isdecimal() for c in normalized)
            length = "pair" if places == 8 else "one" if places == 4 else "fragment"
            event(f"conflicting {source_kind} {length} difference {wrong}")
        if source_pairs:
            event("valid range conflict")
        elif len(given) >= 2:
            event("isolated years conflict")
        else:
            event("one year conflict")
    else:
        event("date consistent")
    frame = job._frame(source)
    if frame is None:
        event("multiple inputs")
        frame = {}
    labels = {k: job._Evidence() for k in job._FIELDS}
    for k, value in frame.items():
        labels[k].add(value)
    anchored = any(job._heading(s) in job._HISTORY_KEYS or job._labeled(s, job._PERIODS) for s in source)
    joint = False
    permits = True
    for scale in (False, True):
        panel = rows.read_rows(crops, resume._read, scaled=scale)
        if not job._consistent(panel, dates):
            event("panel dates")
            permits = False
        if any(job._heading(s) in job._OTHER_KEYS for s in panel):
            event("panel section")
            permits = False
        pair = job._frame(panel)
        if pair is None:
            event("multiple panel labels")
            permits = False
            continue
        joint |= len(pair) == 2
        anchored |= any(job._heading(s) in job._HISTORY_KEYS for s in panel)
        for k, value in pair.items():
            labels[k].add(value)
    if not anchored:
        event("unanchored")
    if joint:
        event("both in panel")
    if not job._both_rows(crops[-2:], labels, together=joint):
        event("separate rows refused")
        permits = False
    reasons = []
    for k, target in zip(("title", "company"), expected[:2], strict=True):
        read = labels[k]
        word = read.choose(frame.get(k, ""))
        if word:
            kind = "ok" if canonical("name", word) == target else "wrong"
        elif read.choose(""):
            kind = "original conflict"
        elif not read.words:
            kind = "no value"
        else:
            scores = read.isolated + read.labeled
            rank = sorted(scores.values(), reverse=True)
            top = scores.most_common(1)[0][0]
            if canonical("name", top) != target:
                kind = "uncertain wrong"
            elif rank[0] == 1:
                kind = "single"
            else:
                kind = "competing"
        if job._word(frame.get(k, "")):
            event(k + (" original correct" if canonical("name", frame[k]) == target else " original wrong"))
        event(k + " " + kind)
        reasons.append(kind)
    condition = "blocked" if not permits else "unanchored" if not anchored else "unscoped" if not job._scope(text) else (
        "date conflict" if not job._consistent(source, dates) else "eligible")
    event("fields " + condition + " " + "/".join(reasons))



def _compare_rows(gray, text, stats):
    """Build hypotheses from pixels and OCR alone. Return predictions only for aggregate scoring."""
    from kadr_intake.image_resume import _read
    from work_years import _word_shape

    record = {}
    hits = []
    for cut in (120, 155, 180, 100, 138, 168, 90, 195, 110):
        try:
            if result := years._find(gray, cut):
                hits.append((cut, *result))
        except years._InconclusiveMaskError:
            stats["study ambiguous date"] += 1
            return
        if len(hits) >= 2:
            break
    if not hits:
        stats["study invisible date"] += 1
        return
    _, band, dates = hits[0]
    if any(value != dates or any(abs(a - b) > 3 for a, b in zip(other, band)) for _, other, value in hits):
        stats["study inconsistent date"] += 1
        return
    crops = rows.above_period(gray, band)
    if len(crops) < 2:
        stats["study no frames"] += 1
        return
    record["dates"] = dates
    stats[f"study masks {hits[-1][0]}"] += 1
    original = job._lines(text)
    panels = [original] + [rows.read_rows(crops, _read, scaled=scale) for scale in (False, True)]
    name_by_position = []
    direct = [Counter(), Counter()]
    sections = Counter()
    cells = []
    experiments = [(1, False), (1.5, False), (2, False), (1, True), (2, True), (2.5, False), (3, False)]
    for n, crop in enumerate(crops[-2:]):
        bundle = [("row", crop)]
        if parts := rows.split_rtl(crop):
            bundle.extend([("label", parts[0]), ("value", parts[1])])
        for tag, component in bundle:
            for scale, binary in experiments[:4 if tag == "label" else 7]:
                cells.append((n, tag, _tile(component, scale, binary)))
    if len(crops) == 3:
        for scale, binary in experiments[:4]:
            cells.append((2, "heading", _tile(crops[0], scale, binary)))
    left, top, right, bottom = band
    line = gray.crop((0, top, gray.width, bottom))
    box = line.point(lambda px: 255 if px < 135 else 0).getbbox()
    if box:
        for scale, binary in experiments[:6]:
            cells.append((3, "period", _tile(line.crop(box), scale, binary)))
    observed = [[], []]
    for i in range(0, len(cells), 15):
        run = cells[i:i+15]
        readings = _batch([cell for _, _, cell in run], stats)
        for (n, tag, _), output in zip(run, readings):
            if not output:
                continue
            if n < 2:
                observed[n].append((tag, output))
            elif n == 2:
                if job._heading(output) in job._HISTORY_KEYS:
                    sections["heading"] += 1
            else:
                value = job._labeled(output, job._PERIODS)
                if value:
                    sections["period"] += 1
                reading = job._period(value or output)
                if reading:
                    sections["range" if reading == dates else "wrong"] += 1
    for block in panels:
        for entry in block:
            if job._heading(entry) in job._HISTORY_KEYS:
                sections["heading"] += 1
            if job._labeled(entry, job._PERIODS):
                sections["period"] += 1
    for n, crop in enumerate(crops[-2:]):
        pair = rows.split_rtl(crop)
        labels = Counter()
        for tag, reading in observed[n]:
            for key, group in job._FIELDS.items():
                if (tag == "label" and job._heading(reading) in {job._heading(x) for x in group}
                        or tag == "row" and job._labeled(reading, group)):
                    labels[key] += 1
        if pair:
            scores = []
            for key, aliases in job._FIELDS.items():
                for label in sorted(aliases):
                    if label.isascii():
                        continue
                    if (d := _word_shape(pair[0], label)) is not None:
                        scores.append((d, key))
            if scores:
                best, k = min(scores)
                if best < .33 and all(d > best+.05 for d, other in scores if other != k):
                    if not labels:
                        stats["study label rescued " + k] += 1
                    labels[k] += 1
        if len(labels) != 1:
            stats["study unknown label " + str(n)] += 1
            continue
        key = next(iter(labels))
        if key in name_by_position:
            stats["study repeated label"] += 1
            return
        name_by_position.append(key)
        for source in panels:
            for row in source:
                if reading := job._labeled(row, job._FIELDS[key]):
                    if job._word(reading):
                        direct[n][reading] += 1
        for tag, reading in observed[n]:
            word = reading if tag == "value" else job._labeled(reading, job._FIELDS[key]) if tag == "row" else ""
            if job._word(word):
                direct[n][word] += 1
        scores, votes = {}, Counter()
        for form, count in direct[n].items():
            label = job._word(form)
            votes[label] += count
            if pair and (d := _word_shape(pair[1], form)) is not None:
                scores[label] = min(scores.get(label,1),d)
        if votes:
            record[key] = votes, scores
    status = "ok"
    for entry in original:
        if (parsed := job._period(job._labeled(entry, job._PERIODS) or entry)) and parsed != dates:
            status = "range mismatch"
    if status == "ok" and not job._consistent(original, dates):
        status = "noisy year"
    return record, sections, status, len(hits), bool(job._scope(text))


def _study(gray, text, stats, expected, canonical):
    out = _compare_rows(gray, text, stats)
    if not out:
        return
    record, sections, status, masks, scope = out
    anchored = str(int(bool(sections["period"] or sections["heading"])))
    agreement = "read" if sections["range"] and not sections["wrong"] else "none"
    fields = []
    for key, target in zip(("title", "company"), expected[:2], strict=True):
        if key not in record:
            fields.append("no")
            continue
        votes, scores = record[key]
        name = max(votes, key=lambda word: (votes[word], -scores.get(word,1)))
        score = votes[name]
        state = "right" if canonical("name", name) == target else "wrong"
        shape = int(scores.get(name,1.0) * 10)
        strength = min(3, score)
        stats[f"study {key} {state} shape {shape} count {strength}"] += 1
        fields.append(state)
    if "no" in fields:
        stats["study missing " + "/".join(fields)] += 1
    else:
        correct = fields == ["right"]*2 and record["dates"] == tuple(expected[2:])
        stats[f"study pair {correct} masks {masks} {status} scoped {int(scope)} anchored {anchored} range {agreement}"] += 1


def report(inputs, parsed, labels, canonical):
    if Path("/work/job/sample").read_text().strip() != "development":
        raise ValueError("Development comparisons only")
    start = monotonic()
    totals = Counter()
    for path, item in parsed.items():
        if not path.endswith(".jpg") or not hasattr(item, "document"):
            continue
        if monotonic() - start > 185:
            totals["budget"] += 1
            break
        doc = item.document
        saved = fields.resume_fields(doc).get("experience")
        if saved:
            actual = canonical("work", saved.value)
            if actual != labels[path]["work"]:
                if actual and len(actual) == 1 and isinstance(actual[0], tuple) and len(actual[0]) == 4:
                    diff = [k for k, a, b in zip(("title", "company", "from", "to"), actual[0], labels[path]["work"][0]) if a != b]
                    totals["incorrect " + str(saved.source) + " " + "/".join(diff)] += 1
                else:
                    totals["incorrect structure"] += 1
            continue
        totals["examined"] += 1
        with Image.open(BytesIO(inputs[path]), formats=["JPEG"]) as scan:
            gray = aligned_scan(scan) or scan.convert("L")
        if hasattr(job, "_both_rows"):
            _decisions(gray, doc.pages[0], labels[path]["work"][0], canonical, totals)
            _study(gray, doc.pages[0], totals, labels[path]["work"][0], canonical)
        value = _measure(gray, doc.pages[0], totals)
        if not value:
            continue
        evidence, dates, groups = value
        expected = labels[path]["work"][0]
        matches = []
        for key, target in zip(("title", "company"), expected[:2], strict=True):
            scores = groups[key].most_common()
            rank = [i for i, (word, _) in enumerate(scores) if canonical("name", word) == target]
            if not scores:
                state = "absent"
            elif not rank:
                state = "wrong"
            elif rank[0] > 0 or (len(scores)>1 and scores[0][1] == scores[1][1]):
                state = "ambiguous"
            else:
                state = "single" if scores[0][1] == 1 else "unique" if len(scores) == 1 else "leader"
            totals[f"{key} {state}"] += 1
            matches.append(state)
        totals["joint " + " ".join(matches)] += 1
        exact = set(matches) <= {"leader", "unique", "single"}
        totals[("clear " if exact else "unclear ") + " ".join(evidence)] += 1
        totals["dates exact" if dates == tuple(expected[2:]) else "dates wrong"] += 1
    totals["elapsed_ms"] = round((monotonic() - start) * 1000)
    return dict(totals.most_common())

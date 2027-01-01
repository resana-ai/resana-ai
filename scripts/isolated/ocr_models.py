"""Evaluate the alternate Persian LSTM on synthetic dev scans after scoring only."""

from collections import Counter
from hashlib import sha1
import io
from pathlib import Path
import subprocess
import tempfile
from time import monotonic
from urllib.request import urlopen


# The fixed Git blob is also verified before it can be loaded in Tesseract.
DATA_REVISION = "62367fe704461011109aafb29855b0ebb74b6f3d"
FAS_BLOB = "326a26e8522dce12596fc0de314710c5cc7055d0"
SIZE = 3_325_955


def acquire(directory):
    src = f"https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/{DATA_REVISION}/fas.traineddata"
    with urlopen(src, timeout=30) as response:
        data = response.read(SIZE + 1)
    if len(data) != SIZE or sha1(f"blob {SIZE}\0".encode() + data).hexdigest() != FAS_BLOB:
        raise ValueError("Unexpected OCR asset")
    (directory / "fas.traineddata").write_bytes(data)


def read(directory, pixels, mode):
    return subprocess.run([
        "/usr/bin/tesseract", "stdin", "stdout", "--tessdata-dir", str(directory),
        "-l", "fas", "--psm", mode,
    ], check=True, input=pixels, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=8, env={"LANG": "C.UTF-8", "OMP_THREAD_LIMIT": "1"}
    ).stdout.decode("utf-8", errors="replace")[:40000]


def observations(doc, page, canonical):
    from kadr_intake import resume_fields as reader, work_block

    retry = doc.model_copy(update={"pages": [page], "fields": {}})
    fields = reader.resume_fields(retry)
    def stored(field):
        return getattr(fields.get(field), "value", None)
    labels = {}
    lines = work_block._lines(page)
    for key, keys in (("role", reader._ROLES), ("firm", reader._COMPANIES),
                      ("years", reader._PERIODS)):
        cells = [value for line in lines if (value := reader._labeled(line, keys))]
        if len(cells) == 1:
            labels[key] = reader._period(cells[0]) if key == "years" else canonical("name", cells[0])
    return {
        "record": canonical("work", stored("experience")),
        "name": canonical("name", stored("name")),
        "labels": labels,
        "printed": canonical("name", page) or "",
    }


def compare(labels, inputs, prepared, canonical):
    """Read images without hints. The answer key only contributes to aggregate counts."""
    from PIL import Image, ImageOps
    from kadr_common.ocr_scan import aligned_scan

    totals = Counter()
    if Path("/work/job/sample").read_text().strip() != "development":
        raise RuntimeError("Model diagnostics are for development only")
    with tempfile.TemporaryDirectory() as temp:
        try:
            acquire(Path(temp))
        except (OSError, ValueError):
            return {"model_unavailable": 1}
        start = monotonic()
        for path, material in prepared.items():
            if not path.endswith(".jpg") or not hasattr(material, "document"):
                continue
            doc = material.document
            if len(doc.pages) != 1:
                continue
            if monotonic() - start >= 220:
                totals["budget"] += 1
                break
            try:
                with Image.open(io.BytesIO(inputs[path]), formats=["JPEG"]) as image:
                    gray = aligned_scan(image) or image.convert("L")
                box = gray.point(lambda val: 255 if val < 115 else 0).getbbox()
                if not box:
                    continue
                focus = ImageOps.expand(gray.crop(box), border=16, fill=255)
                buf = io.BytesIO()
                focus.save(buf, format="PNG", compress_level=1)
                reads = {"current": observations(doc, doc.pages[0], canonical)}
                for mode in ("6", "11"):
                    page = read(temp, buf.getvalue(), mode)
                    reads[mode] = observations(doc, page, canonical)
            except (OSError, ValueError, subprocess.SubprocessError):
                totals["read_error"] += 1
                continue
            totals["scans"] += 1
            actual = labels[path]
            target, = actual["work"]
            expected = {"role": target[0], "firm": target[1], "years": tuple(target[2:])}
            for tag, obs in reads.items():
                for key, wanted in (("name", actual["name"]), ("record", [target])):
                    value = obs[key]
                    category = "missing" if not value else "exact" if value == wanted else "wrong"
                    totals[f"{tag} {key} {category}"] += 1
                available = {k for k, value in expected.items() if obs["labels"].get(k) == value}
                totals[tag + " labelled " + (" ".join(sorted(available)) or "none")] += 1
                if all(s in obs["printed"] for s in target):
                    totals[tag + " complete text"] += 1
            if reads["current"]["record"] == [target]:
                continue
            for kind, group in (("second", ["6", "11"]), ("all", list(reads))):
                chosen = {}
                for key in expected:
                    votes = Counter(reads[mode]["labels"].get(key) for mode in group)
                    chosen[key] = next((v for v, n in votes.items() if v and n >= 2), None)
                if chosen == expected:
                    totals[kind + " agreement correct"] += 1
                elif all(chosen.values()):
                    totals[kind + " agreement wrong"] += 1
                if all(any(reads[mode]["labels"].get(key) == value for mode in group)
                       for key, value in expected.items()):
                    totals[kind + " all fields present"] += 1
                if any(reads[mode]["record"] == [target] for mode in group):
                    totals[kind + " full record present"] += 1
        totals["elapsed_ms"] = round((monotonic() - start) * 1000)
    return dict(totals)

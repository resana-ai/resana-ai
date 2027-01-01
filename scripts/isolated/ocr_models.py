"""Compare on-device line readings on synthetic development scans only.

Use the Apache-2.0 Arabic PP-OCRv5 mobile recognizer from PaddlePaddle.
No applicant image, label, reading, or test account is sent to any service.
This diagnostic runs after benchmark scoring and never writes back to Kadr.
"""

from collections import Counter
from hashlib import sha1, sha256
from io import BytesIO
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from time import monotonic

# https://huggingface.co/PaddlePaddle/arabic_PP-OCRv5_mobile_rec_onnx
REVISION = "14aaedcd75825982689ecf5cd64ab33ee083215a"
MODEL = "799113ebf267fbe742deb99eb36e8d42c9ddc5291ceacf92add41b4d52a59110"
CONFIG = "bfc972d4c07cf0654e07ed9451a3868d325b95b9"


def acquire():
    source = "https://huggingface.co/PaddlePaddle/arabic_PP-OCRv5_mobile_rec_onnx/resolve/"
    def fetch(name, maximum):
        return subprocess.check_output([
            "curl", "--disable", "-fsSL", "--retry", "2", "--max-time", "35",
            "--max-filesize", str(maximum), source + REVISION + "/inference." + name,
        ], timeout=110, stderr=subprocess.DEVNULL)
    config = fetch("yml", 6200)
    model = fetch("onnx", 8_000_000)
    if (len(config) != 6165 or sha1(b"blob 6165\0" + config).hexdigest() != CONFIG
            or sha256(model).hexdigest() != MODEL):
        raise ValueError("Unexpected recognition data")
    return config, model


def lines(gray):
    """Separate text bands at the light gutters before looking for labels."""
    from PIL import Image
    from kadr_intake.image_contacts import _runs

    mask = gray.point(lambda px: 255 if px < 140 else 0)
    averages = mask.resize((1, mask.height), Image.Resampling.BOX).tobytes()
    for a, b in _runs([int(v > 114) for v in averages]):
        if b - a < max(5, gray.height // 220):
            mask.paste(0, (0, a, gray.width, b))
    candidates = []
    for a, b in _runs(mask.getprojection()[1], max(4, mask.height // 248)):
        if not 10 <= b - a <= 120:
            continue
        row = mask.crop((0, a, gray.width, b))
        for x, y in _runs(row.getprojection()[0], max(36, gray.width // 31)):
            crop = row.crop((x, 0, y, row.height))
            frame = crop.getbbox()
            if frame is None:
                continue
            left, top, right, bottom = frame
            if 10 <= bottom - top <= 100 and 44 <= right-left <= 1650:
                candidates.append(gray.crop((x+left, a+top, x+right, a+bottom)))
    return candidates[:32]


def model_reader():
    from PIL import Image, ImageOps
    import onnxruntime as ort
    import numpy as np
    import yaml

    config, model = acquire()
    chars = ["", *yaml.safe_load(config)["PostProcess"]["character_dict"], " "]
    options = ort.SessionOptions()
    options.inter_op_num_threads = 1
    options.intra_op_num_threads = 1
    options.log_severity_level = 3
    session = ort.InferenceSession(model, options, providers=["CPUExecutionProvider"])
    name = session.get_inputs()[0].name

    def read(image, pad):
        margin = max(1, round(pad * image.height))
        framed = ImageOps.expand(image, border=margin, fill=255)
        width = min(1280, int(48 * framed.width / framed.height + 0.999))
        line = framed.resize((width, 48), Image.Resampling.BILINEAR)
        value = np.asarray(line, dtype=np.float32) / 127.5 - 1
        tensor = np.zeros((1, 3, 48, max(width, 320)), dtype=np.float32)
        tensor[0, :, :, :width] = value
        scores = session.run(None, {name: tensor})[0][0]
        if scores.shape[1] != len(chars):
            raise ValueError("Unexpected dictionary size")
        symbols = scores.argmax(axis=1)
        retained = (symbols != 0) & np.concatenate(([True], symbols[1:] != symbols[:-1]))
        tokens = symbols[retained]
        text = "".join(chars[i] for i in tokens)
        return text.strip()
    return read


def readings(line):
    # Some models emit visual order. Keep number runs together in the RTL view.
    ascii_runs = re.findall(r"[a-zA-Z0-9./+@_%-]+|.", line)
    localized = re.findall(r"[a-zA-Z0-9٠-٩۰-۹./+@_%-]+|.", line)
    return line, "".join(reversed(ascii_runs)), "".join(reversed(localized))


def measure(doc, pages, canonical):
    from kadr_intake import resume_fields as reader, work_block

    text = "\n".join(pages)
    source = doc.model_copy(update={"pages": [text], "fields": {}})
    records = reader.resume_fields(source)
    work = getattr(records.get("experience"), "value", None)
    result = {"record": canonical("work", work), "text": canonical("name", text) or ""}
    rows = work_block._lines(text)
    for key, wanted in (("role", reader._ROLES), ("firm", reader._COMPANIES),
                        ("years", reader._PERIODS)):
        options = [v for row in rows if (v := reader._labeled(row, wanted))]
        if len(options) == 1:
            result[key] = (reader._period(options[0]) if key == "years"
                           else canonical("name", options[0]))
    return result


def score(totals, results, label):
    truth = label["work"]
    role, firm, start, end = truth[0]
    needed = {"role": role, "firm": firm, "years": (start, end)}
    for key, reading in results.items():
        if reading["record"] == truth:
            totals[key + " exact record"] += 1
        elif reading["record"]:
            totals[key + " wrong record"] += 1
        if all(value in reading["text"] for value in truth[0]):
            totals[key + " complete text"] += 1
        if label["name"] in reading["text"]:
            totals[key + " name in text"] += 1
        for field, value in needed.items():
            if reading.get(field):
                totals[key + " " + field + (" right" if reading[field] == value else " wrong")] += 1
    if results["current"]["record"] == truth:
        return
    for number in range(3):
        views = [results[f"{number}-{level}"] for level in range(2)]
        if any(item["record"] == truth for item in views):
            totals[f"{number} extra correct"] += 1
        if views[0]["record"] and views[0]["record"] == views[1]["record"]:
            totals[f"{number} repeat " + ("correct" if views[0]["record"] == truth else "wrong")] += 1
        if all(any(item.get(key) == value for item in [results["current"], *views])
               for key, value in needed.items()):
            totals[f"{number} all fields covered"] += 1
        if all(any(value in item["text"] for item in [results["current"], *views])
               for value in truth[0]):
            totals[f"{number} all values found"] += 1


def compare(labels, inputs, prepared, canonical):
    from PIL import Image
    from kadr_common.ocr_scan import aligned_scan

    if Path("/work/job/sample").read_text().strip() != "development":
        raise RuntimeError("Model diagnostics require the development split")
    totals = Counter()
    phase = "libraries"
    try:
        with tempfile.TemporaryDirectory() as libs:
            subprocess.run([
                "uv", "pip", "install", "--target", libs, "--only-binary=:all:",
                "numpy==2.6.0", "onnxruntime==1.32.0", "pyyaml==6.0.3",
            ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=150)
            sys.path.append(libs)
            phase = "weights"
            read = model_reader()
            start_time = monotonic()
            phase = "inference"
            for path, material in prepared.items():
                if not path.endswith(".jpg") or not hasattr(material, "document"):
                    continue
                if monotonic() - start_time >= 180:
                    totals["budget"] += 1
                    break
                doc = material.document
                with Image.open(BytesIO(inputs[path]), formats=["JPEG"]) as image:
                    gray = aligned_scan(image) or image.convert("L")
                crops = lines(gray)
                totals["lines"] += len(crops)
                results = {"current": measure(doc, doc.pages[0].splitlines(), canonical)}
                for k, pad in enumerate((0.09, 0.21)):
                    values = [readings(read(im, pad)) for im in crops]
                    for n in range(3):
                        results[f"{n}-{k}"] = measure(doc, [raw[n] for raw in values], canonical)
                score(totals, results, labels[path])
                totals["scans"] += 1
            totals["elapsed_ms"] = round((monotonic() - start_time) * 1000)
    except Exception as exc:
        trace = exc.__traceback__
        while trace.tb_next and trace.tb_next.tb_frame.f_code.co_filename == __file__:
            trace = trace.tb_next
        totals[f"{phase} {type(exc).__name__} line {trace.tb_lineno}"] += 1
    return dict(totals)

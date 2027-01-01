"""Measure public Kadr intake using only the staged revision and fresh synthetic files."""

import argparse
import hashlib
import io
import json
import os
import platform
import re
import subprocess
import sys
import time
import unicodedata
import zipfile
from collections import Counter, defaultdict
from datetime import UTC, datetime
from itertools import combinations_with_replacement, product
from pathlib import Path

import guides

# Only pytest imports this file as a test module. The outer staging interpreter
# deliberately has no dependency on the product virtual environment.
if "pytest" in sys.modules:
    import pytest

    pytestmark = [pytest.mark.anyio, pytest.mark.integration]

BASE = Path("/work/bench")
TREE = BASE / "kadr"
CASES = BASE / "cases"
INDEX = CASES / "index.json"
OUT = guides.OUT / "benchmark.json"
SPLITS = ("development", "holdout", "confirmation")
KINDS = {"pdf": ".pdf", "docx": ".docx", "scan": ".jpg"}
FIELDS = {"name": "name", "mobile": "phone", "email": "email", "work": "experience"}
TOTAL = 300
DEADLINE = 120
REQUIRED = 285


def save(report, stage):
    report.update(stage=stage, updated=datetime.now(UTC).isoformat())
    temp = BASE / "progress.json"
    temp.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    temp.replace(OUT)


class InvalidMeasurement(Exception):
    pass


def require(condition, check):
    # Only constant diagnostic codes are allowed in the public receipt.
    if not condition:
        raise InvalidMeasurement(check)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(field, value):
    if value is None or value == "" or value == []:
        return None
    if field == "work":
        # One exact, order-independent work history. Extra or partial records are errors.
        if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
            return ("invalid",)
        return sorted(
            tuple(canonical("name", str(item.get(key, ""))) or "" for key in ("title", "company", "from", "to"))
            for item in value
        )
    text = unicodedata.normalize("NFC", str(value)).strip().casefold()
    text = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك", "01234567890123456789یک"))
    text = re.sub(r"[\u200c-\u200f\u202a-\u202e\u2066-\u2069]", "", text)
    if field == "mobile":
        text = re.sub(r"[\s()-]", "", text)
        return re.sub(r"^(?:\+98|0098|98)?(?=9[0-9]{9}$)", "0", text)
    return re.sub(r"\s+", "", text) if field == "name" else text


def truth(case):
    work = [
        {"title": job["role"], "company": job["company"], "from": job["start"], "to": job["end"]}
        for job in case["work"]
    ]
    return {field: canonical(field, work if field == "work" else case[field]) for field in FIELDS}


def corpus(report):
    index = json.loads(INDEX.read_bytes())
    rows = index["cases"]
    require(index["version"] == 1 and index["split"] == report["split"], "split")
    require(re.fullmatch("[0-9a-f]+", index["seed"]), "seed")
    require(Counter(r["kind"] for r in rows) == {k: 100 for k in KINDS}, "format_counts")
    require(len({r["id"] for r in rows}) == len({r["sha256"] for r in rows}) == TOTAL, "unique_files")
    labels, inputs, ordered = {}, {}, defaultdict(bytearray)
    people, names = defaultdict(list), defaultdict(set)
    for number, row in enumerate(rows, 1):
        kind, identity = row["kind"], row["identity"]
        path = CASES / row["filename"]
        require(path.parent == CASES and path.suffix == KINDS[kind] and not path.is_symlink(), "path")
        data = path.read_bytes()
        require(0 < len(data) <= 10 * 1024**2 and digest(data) == row["sha256"], "input_hash")
        if kind == "docx":
            with zipfile.ZipFile(io.BytesIO(data)) as doc:
                require("word/document.xml" in doc.namelist(), "docx")
        else:
            require(data.startswith(b"%PDF-" if kind == "pdf" else b"\xff\xd8\xff"), "signature")
        values = truth(row)
        require(identity and all(values.values()) and all(map(all, values["work"])), "labels")
        require(re.fullmatch(r"09\d{9}", values["mobile"]) and "@" in values["email"], "contacts")
        name = f"upload-{number:03}{path.suffix}"
        inputs[name], labels[name] = data, values
        people[identity].append(name)
        names[values["name"]].add(identity)
        for group in ("all", kind):
            ordered[group].extend(bytes.fromhex(row["sha256"]))
    require(Counter(map(len, people.values())) == {1: 180, 2: 60}, "pair_counts")
    pairs = {tuple(sorted(v)) for v in people.values() if len(v) == 2}
    require(all(labels[a] == labels[b] and Path(a).suffix != Path(b).suffix for a, b in pairs), "pair_truth")
    require(all(len({v[k] for v in labels.values()}) == 240 for k in ("mobile", "email")), "unique_contacts")
    collisions = sum(n * (n - 1) // 2 for n in map(len, names.values()))
    require(collisions > 0, "namesakes")
    report["corpus"] = {
        "files": len(inputs), "identities": len(people), "pairs": len(pairs),
        "namesake_identity_pairs": collisions, "index_sha256": guides.digest(INDEX),
        "ordered_binary_digests_sha256": {k: digest(v) for k, v in ordered.items()},
        "seed": index["seed"], "input_bytes": sum(map(len, inputs.values())),
    }
    return inputs, labels, pairs


def archives(inputs):
    """Preserve generator order and use the actual request limit on each staff upload."""
    from kadr_common.import_issues import MAX_ARCHIVE_BYTES

    # The corpus files already contain compressed streams. Stored entries have
    # fixed overhead (local header, central directory, ASCII name and footer).
    groups, size = [[]], 22
    for name, data in inputs.items():
        cost = 76 + 2 * len(name) + len(data)
        if size + cost > MAX_ARCHIVE_BYTES:
            groups.append([])
            size = 22
        groups[-1].append(name)
        size += cost
    for group in groups:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            for name in group:
                archive.writestr(zipfile.ZipInfo(name), inputs[name])
        require(group and buf.tell() <= MAX_ARCHIVE_BYTES, "archive_limit")
        yield group, buf.getvalue()


def metrics(tp, fp, fn):
    def ratio(a, b):
        return round(a / b, 6) if b else None

    return {
        "tp": tp, "fp": fp, "fn": fn, "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn), "f1": ratio(2 * tp, 2 * tp + fp + fn),
    }


def field_scores(labels, extracted):
    scores = {}
    for kind, suffix in {"all": "", **KINDS}.items():
        files = [name for name in labels if name.endswith(suffix)]
        scores[kind] = {"files": len(files)}
        for field, key in FIELDS.items():
            found = [
                canonical(field, extracted.get(name, {}).get(key, {}).get("value"))
                for name in files
            ]
            correct = sum(v == labels[name][field] for name, v in zip(files, found, strict=True))
            present = sum(v is not None for v in found)
            scores[kind][field] = metrics(correct, present - correct, len(files) - correct)
    return scores


def pair_scores(expected, predicted):
    def count(known, found):
        return metrics(len(known & found), len(found - known), len(known - found))

    def groups(pairs, group):
        return {
            pair for pair in pairs if sorted(Path(name).suffix for name in pair) == group
        }

    scores = {"all": count(expected, predicted)}
    for left, right in combinations_with_replacement(KINDS, 2):
        group = sorted((KINDS[left], KINDS[right]))
        scores[f"{left}_{right}"] = count(groups(expected, group), groups(predicted, group))
    return scores


async def queue(recruiter, job_id, uploads):
    import httpx

    batches = {}
    async with httpx.AsyncClient(timeout=60) as http:
        for number, (group, data) in enumerate(uploads, 1):
            request = {"name": f"resumes-{number}.zip", "content_type": "application/zip", "size": len(data)}
            ticket = (await recruiter.post("/v1/uploads", json=request)).raise_for_status().json()
            url = httpx.URL(ticket["upload_url"])
            require(url.host == "127.0.0.1" and url.scheme == "http", "upload_origin")
            (await http.put(url, content=data, headers={"Content-Type": "application/zip"})).raise_for_status()
            body = {"job_id": job_id, "kind": "zip", "file_id": ticket["upload_id"]}
            batch = (await recruiter.post("/v1/imports", json=body)).raise_for_status().json()
            batches[batch["id"]] = (ticket["upload_id"], dict(enumerate(group, 1)))
    require(len(batches) == len(uploads), "upload_count")
    return batches


async def intake(stack, recruiter, job_id, inputs, monkeypatch, report):
    from kadr_intake.handler import PreparedResume, fields_payload

    worker = stack.workers["intake"]
    prepare = worker._prepare_resume
    parsed, responses = {}, []

    async def observe(tenant, bundle, entry, name, suffix):
        # Preserve the real result even when neither contact can be admitted.
        result = await prepare(tenant, bundle, entry, name, suffix)
        parsed[name] = result
        return result

    async def receipt(response):
        if response.request.url.path == "/internal/v1/intake/applications" and response.is_success:
            acknowledged = time.monotonic()
            await response.aread()
            responses.append((acknowledged, json.loads(response.request.content), response.json()))

    uploads = list(archives(inputs))
    report["corpus"]["archives"] = [{"files": len(names), "sha256": digest(data)} for names, data in uploads]
    report["reader_parallelism"] = worker.zip_parallelism
    save(report, "upload_and_parse")
    hooks = worker.internal._http.event_hooks["response"]
    with monkeypatch.context() as watch:
        watch.setattr(worker, "_prepare_resume", observe)
        hooks.append(receipt)
        try:
            start = time.monotonic()
            batches = await queue(recruiter, job_id, uploads)
            queued = time.monotonic()
            await stack.settle()
            settled = time.monotonic()
        finally:
            hooks.remove(receipt)

    require(set(parsed) == set(inputs), "processed_files")
    extracted, received = {}, {}
    methods = Counter()
    for name, item in parsed.items():
        if isinstance(item, PreparedResume):
            require(item.metadata["sha256"] == digest(inputs[name]), "stored_hash")
            extracted[name] = fields_payload(item.document)
            method = item.document.method
            require(method in ("ocr", "text") and (not name.endswith(".jpg") or method == "ocr"), "ocr")
            methods[method] += 1
    for at, body, ack in responses:
        archive, group = batches[body["batch_id"]]
        name = group[body["batch_row"]]
        require(
            body["file_name"] == name and name not in received and body["batch_file_id"] == archive
            and body["tenant_id"] == stack.org and body["job_id"] == job_id
            and body["core_file_id"] == parsed[name].stored and ack["parsed_inline"]
            and body["parsed"]["sha256"] == digest(inputs[name])
            and body["parsed"]["fields"] == extracted[name],
            "admission_binding",
        )
        received[name] = (at - start, body, ack)
    report["parser"] = {"methods": dict(methods), "missing": TOTAL - len(extracted)}
    report["runtime"] = {
        "clock": "Monotonic from first upload request to each inline admission response. "
                 "One deadline covers all ZIPs. Confirmed against committed receipts and signed-in cards.",
        "queued_seconds": round(queued - start, 3),
        "settled_seconds": round(settled - start, 3),
    }
    return batches, extracted, received, parsed


async def items(user, endpoint):
    result, params = {}, {}
    while True:
        page = (await user.get(endpoint, params=params)).raise_for_status().json()
        for item in page["items"]:
            require(item["id"] not in result, "duplicate_page")
            result[item["id"]] = item
        if not page.get("next_cursor"):
            return result
        require(page["items"] and len(result) <= TOTAL, "cursor")
        params = {"cursor": page["next_cursor"]}


async def validate_batches(session, recruiter, batches, received):
    from kadr_api.models import ImportBatch
    from kadr_common.import_issues import MESSAGES

    issues = Counter()
    for key, (archive, group) in batches.items():
        batch = await session.get(ImportBatch, key)
        detail = (await recruiter.get("/v1/imports/" + key)).raise_for_status().json()
        confirmed = {n for n, name in group.items() if name in received}
        failed = group.keys() - confirmed
        require(
            batch.file_id == archive and batch.status == detail["status"] == "done"
            and batch.total == detail["total"] == len(group)
            and batch.succeeded == detail["succeeded"] == len(confirmed)
            and batch.failed == detail["failed"] == len(failed)
            and sorted(r["row"] for r in batch.rows) == sorted(confirmed)
            and sorted(e["row"] for e in detail["errors"]) == sorted(failed),
            "commit_reconciliation",
        )
        for error in detail["errors"]:
            require(error["file"] == group[error["row"]] and error["code"] in MESSAGES, "report_row")
            issues[error["code"]] += 1
    return dict(issues)


def strong_binding(name, body, labels):
    # A scan, inferred direction, weak contact or one shared channel can suggest review only.
    fields = body["parsed"]["fields"]
    return (
        not name.endswith(".jpg") and not body["contacts_from_ocr"] and not body["phone_from_layout"]
        and not body.get("email_from_layout", False)
        and all(0.7 <= fields.get(k, {}).get("confidence", 0) <= 1 for k in ("email", "phone"))
        and canonical("name", body["name"]) == labels[name]["name"]
        and [canonical("mobile", p) for p in body["phones"]] == [labels[name]["mobile"]]
        and [canonical("email", e) for e in body["emails"]] == [labels[name]["email"]]
    )


async def stored_channels(stack, received, unrelated):
    """Separate duplicate claims, missing contact data and held reader input after a replay."""
    from sqlalchemy import select

    from kadr_api.db import tenant_session
    from kadr_api.models import Candidate, CandidateContact

    if not unrelated:
        return {}
    ids = {name: received[name][2]["candidate_id"] for pair in unrelated for name in pair}
    async with tenant_session(stack.app.state.sessionmaker, stack.org) as session:
        people = {p.id: p for p in await session.scalars(
            select(Candidate).where(Candidate.tenant_id == stack.org, Candidate.id.in_(set(ids.values())))
        )}
        contacts = defaultdict(list)
        for row in await session.scalars(select(CandidateContact).where(
            CandidateContact.tenant_id == stack.org, CandidateContact.candidate_id.in_(set(ids.values()))
        )):
            fields = people[row.candidate_id].field_sources or {}
            info = fields.get(row.kind) or {}
            tag = "direct"
            if info.get("low_confidence"):
                if info.get("layout_contact_id") == row.id:
                    tag = "layout"
                elif info.get("scan_contact_id") == row.id:
                    tag = "scan"
                else:
                    tag = "held"
            channel = "email" if row.kind == "email" else "phone"
            contacts[row.candidate_id].append(channel + "-" + tag + ("-claim" if row.claimed else ""))
        def source(name):
            return Path(name).suffix + ":" + "/".join(sorted(contacts[ids[name]]))
        return dict(Counter(" + ".join(sorted(map(source, pair))) for pair in unrelated))


def evidence_comparison(received, actual, expected, suggested):
    """Post-replay categories only. Neither identities nor contact values leave the job."""
    def channels(name, field):
        body = received[name][1]
        kind = "mobile" if field == "phone" else "email"
        submitted = {canonical(kind, x) for x in body[field + "s"] if x}
        receipt = body["parsed"]["fields"].get(field, {})
        parsed = canonical(kind, receipt["value"]) if receipt.get("value") else ""
        if not submitted:
            return ("parse-only" if parsed else "none"), ({parsed} if parsed else set())
        if len(submitted) != 1:
            return "multiple", submitted
        if body["contacts_from_ocr"] or name.endswith(".jpg"):
            source = "scan"
        elif body.get(field + "_from_layout"):
            source = "layout"
        else:
            source = "text"
        tag = "agreed" if parsed in submitted else "changed" if parsed else "single"
        return source + "-" + tag, submitted

    def compare(pair):
        shape = []
        for kind in ("email", "phone"):
            (sa, a), (sb, b) = (channels(item, kind) for item in pair)
            if not a or not b:
                result = "absent"
            elif a & b:
                result = "overlap"
            else:
                result = "different"
            shape.append(kind + ":" + result + ":" + "/".join(sorted((sa, sb))))
        return " ".join(shape)

    return {
        label: dict(Counter(compare(p) for p in records if all(n in received for n in p)))
        for label, records in [
            ("unrelated", actual - expected), ("missed", expected - actual),
            ("correct_review", suggested & expected),
        ]
    }


async def verify(stack, recruiter, job, batches, received, labels, truth_pairs, report):
    from sqlalchemy import select

    from kadr_api.db import tenant_session
    from kadr_api.models import Application, CandidateFile, CandidateMerge, DuplicateSuggestion
    from kadr_api.services.candidates import delivery_contacts

    owner = await stack.as_user("negar")
    other = await stack.as_user("parisa", org=stack.other_org)
    endpoints = ("/v1/candidates", "/v1/imports", "/v1/duplicates")
    isolated = stack.org != stack.other_org
    for endpoint in endpoints:
        if await items(other, endpoint):
            isolated = False
    report["isolation"] = {
        "local_oidc": True, "organizations": 2, "other_workspace_empty": isolated,
        "directories": ["candidates", "imports", "duplicates"],
    }

    cards = await items(recruiter, f"/v1/jobs/{job}/applications")
    reviews = await items(owner, "/v1/duplicates")
    directory = await items(owner, "/v1/candidates")
    groups = defaultdict(list)
    for name, (_, _, ack) in received.items():
        groups[ack["candidate_id"]].append(name)
    require(set(groups) == set(directory), "directory_reconciliation")
    require({ack["application_id"] for _, _, ack in received.values()} == set(cards), "pipeline_cards")

    incorrect_contacts, automatic, unjustified = 0, set(), set()
    accepted, extra = [], 0
    async with tenant_session(stack.app.state.sessionmaker, stack.org) as session:
        report["issues"] = await validate_batches(session, recruiter, batches, received)
        recorded = set(await session.scalars(select(DuplicateSuggestion.id)))
        require(recorded == set(reviews), "visible_reviews")
        require(await session.scalar(select(CandidateMerge.id).limit(1)) is None, "unexpected_merge")
        for cid, names in groups.items():
            application = received[names[0]][2]["application_id"]
            card = cards[application]
            app = await session.get(Application, application)
            file = await session.get(CandidateFile, app.resume_file_id)
            require(
                app.job_id == card["job_id"] == job and app.candidate_id == card["candidate_id"] == cid
                and card["intake_status"] == app.intake_status == "complete"
                and card["status"] == "active" and card["stage_id"] == app.stage_id
                and card["source"]["type"] == "import" and card["source"]["channel"] == "zip"
                and file.parse_status == "parsed" and file.candidate_id == cid
                and file.application_id == application and file.name == names[0]
                and file.sha256 == received[names[0]][1]["parsed"]["sha256"]
                and len(app.extra_sources) == len(names) - 1
                and all(s["type"] == "import" and s["channel"] == "zip" for s in app.extra_sources),
                "durable_pipeline",
            )
            emails, phones = await delivery_contacts(session, cid)
            for key, values in (("email", emails), ("mobile", phones)):
                incorrect_contacts += sum(
                    any(canonical(key, value) != labels[name][key] for name in names)
                    for value in values
                )
            for index, name in enumerate(names):
                elapsed, body, ack = received[name]
                require(ack["application_id"] == application and ack["created"] == (index == 0), "receipt")
                if not index:
                    require(ack["file_id"] == file.id and file.core_file_id == body["core_file_id"], "file_ref")
                    accepted.append(elapsed)
                    continue
                extra += 1
                for first in names[:index]:
                    pair = tuple(sorted((first, name)))
                    automatic.add(pair)
                    if pair not in truth_pairs or not all(
                        strong_binding(n, received[n][1], labels) for n in pair
                    ):
                        unjustified.add(pair)
                if not any(name in pair for pair in unjustified):
                    accepted.append(elapsed)

    signals, suggested = Counter(), set()
    for review in reviews.values():
        left, right = review["a"]["id"], review["b"]["id"]
        require(
            left != right and left in groups and right in groups and review["status"] == "open"
            and review["signals"] and 0 <= review["confidence"] <= 1,
            "review_binding",
        )
        for signal in review["signals"]:
            require(signal in {"same_phone", "same_email", "name_transliteration", "resume_similarity",
                               "same_city", "conflicting_contacts"}, "review_signal")
            signals[signal] += 1
        suggested.update(tuple(sorted(pair)) for pair in product(groups[left], groups[right]))
    predicted = suggested | automatic
    report["duplicates"] = {
        "pairs": pair_scores(truth_pairs, predicted),
        "open_reviews": len(reviews), "signals": dict(signals), "review_pairs": len(suggested),
        "automatic_pairs": len(automatic), "unjustified_automatic_pairs": len(unjustified),
        "false_automatic_pairs": len(automatic - truth_pairs),
        "wrong_deliverable_contacts": incorrect_contacts,
        "false_namesake_pairs": sum(
            labels[a]["name"] == labels[b]["name"] for a, b in predicted - truth_pairs
        ),
    }
    if report["split"] in {"development", "holdout"}:
        report["duplicates"]["contact_sources"] = evidence_comparison(received, predicted, truth_pairs, suggested)
        report["duplicates"]["unrelated_contacts"] = await stored_channels(stack, received, predicted - truth_pairs)
        def formats(pairs):
            return dict(Counter(
                " + ".join(sorted((Path(a).suffix, Path(b).suffix))) for a, b in pairs
            ))
        report["duplicates"]["missed_formats"] = formats(truth_pairs - predicted)
        report["duplicates"]["unrelated_formats"] = formats(predicted - truth_pairs)
    accepted.sort()
    report["runtime"].update(
        deadline_seconds=DEADLINE, minimum_under_deadline=REQUIRED,
        input_files=TOTAL, receipt_rows=len(received), unique_applications=len(cards),
        reused_applications=extra, represented=len(accepted),
        under_deadline=sum(t < DEADLINE for t in accepted),
        p95_seconds=round(accepted[REQUIRED - 1], 5) if len(accepted) >= REQUIRED else None,
        last_receipt_seconds=round(max((t for t, _, _ in received.values()), default=0), 5),
    )


def gates(report):
    fields = report["fields"]["all"]
    checks = {}
    for field in FIELDS:
        tp, fp, fn = (fields[field][key] for key in ("tp", "fp", "fn"))
        checks[field + "_f1_ge_90pct"] = tp + fn == TOTAL and 20 * tp >= 9 * (2 * tp + fp + fn)
    duplicates = report["duplicates"]
    tp, fp, fn = (duplicates["pairs"]["all"][key] for key in ("tp", "fp", "fn"))
    checks.update(
        precision_ge_98pct=tp > 0 and 100 * tp >= 98 * (tp + fp),
        recall_ge_90pct=tp + fn == 60 and 10 * tp >= 9 * (tp + fn),
        no_unjustified_auto_joins=duplicates["unjustified_automatic_pairs"] == 0,
        no_wrong_deliverable_contacts=duplicates["wrong_deliverable_contacts"] == 0,
        pipeline_under_120s=report["runtime"]["under_deadline"] >= REQUIRED,
        workspace_isolated=report["isolation"]["other_workspace_empty"],
        ocr_observed=report["parser"]["methods"].get("ocr", 0) > 0,
    )
    return checks


async def test_public_intake(stack, factory, monkeypatch):
    report = json.loads(OUT.read_bytes())
    try:
        save(report, "validate_inputs")
        inputs, labels, expected = corpus(report)
        require(not stack.platform_app.state.rt.llm.configured, "model_configured")
        save(report, "job")
        recruiter = await stack.as_user("sara")
        job = await factory.open_job(title="Operations Coordinator")
        settings = await recruiter.patch(
            "/v1/jobs/" + job["id"], json={"auto_screen": False, "auto_ack": False},
            headers={"If-Match": f'"{job["version"]}"'},
        )
        updated = settings.raise_for_status().json()
        require(not updated["auto_screen"] and not updated["auto_ack"], "offline_job")
        await stack.settle()
        batches, extracted, received, parsed = await intake(
            stack, recruiter, job["id"], inputs, monkeypatch, report
        )
        report["fields"] = field_scores(labels, extracted)
        save(report, "verify_receipts")
        await verify(stack, recruiter, job["id"], batches, received, labels, expected, report)
        report["checks"] = gates(report)
        if report["split"] == "development":
            import shapes
            import form_survey

            save(report, "contact_layout")
            if hasattr(form_survey.years, "_find"):
                report["form_survey"] = form_survey.report(inputs, parsed, labels, canonical)
                save(report, "column_layout")
                if hasattr(form_survey.job, "_ink_label"):
                    import company_survey
                    report["company_survey"] = company_survey.report(inputs, parsed, labels, canonical)
                    save(report, "printed_labels")
            report["structure"] = shapes.collect(labels, inputs, parsed, canonical)
        save(report, "measured")
    except Exception as error:
        record_failure(report, error)
        raise


def record_failure(report, error):
    import traceback

    if isinstance(error, InvalidMeasurement):
        report["check_failed"] = str(error)
    report["error"] = type(error).__name__
    report["line"] = next(
        (frame.lineno for frame in reversed(traceback.extract_tb(error.__traceback__))
         if frame.filename == __file__ and frame.name != "require"), None
    )
    save(report, report["stage"])


def fetch(split, revision):
    BASE.mkdir()
    report = {
        "passed": False, "repository": "resana-ai/kadr", "revision": revision, "split": split,
        "generator_sha256": guides.digest(guides.JOB / "corpus.py"),
        "scorer_sha256": guides.digest(Path(__file__)),
        "runner_sha256": guides.digest(guides.JOB / "benchmark.sh"),
        "scope": "Synthetic Persian staff ZIP imports. Local OAuth, PostgreSQL, bundled OCR, "
                 "in-process ASGI and in-memory relay. AI screening and acknowledgement disabled.",
        "scoring": "Each field has one expected value per file. A wrong prediction counts as "
                   "both FP and FN. Work requires every role, employer and both years. "
                   "Normalize letter and digit variants, word spacing, mobile prefixes and email case. "
                   "Duplicate predictions are unordered file pairs from automatic associations "
                   "and open reviews. All 300 files remain in the denominator.",
    }
    save(report, "source")
    guides.ROOT.mkdir(exist_ok=True)
    guides.fetch("kadr", revision, TREE)
    report["uv_lock_sha256"] = guides.digest(TREE / "uv.lock")
    save(report, "dependencies")


def check(split, revision):
    report = json.loads(OUT.read_bytes())
    require(report["split"] == split and report["revision"] == revision, "source_pin")
    require(report["uv_lock_sha256"] == guides.digest(TREE / "uv.lock"), "changed_lock")
    require(report["generator_sha256"] == guides.digest(guides.JOB / "corpus.py"), "generator")
    langs = subprocess.check_output(["tesseract", "--list-langs"], text=True).splitlines()
    require({"fas", "eng"} <= set(langs), "tesseract_languages")
    report.update(
        python=platform.python_version(),
        postgresql=subprocess.check_output(["psql", "--version"], text=True).strip(),
        tesseract=subprocess.check_output(["tesseract", "--version"], text=True).splitlines()[0],
        language_data_sha256={
            lang: guides.digest(Path("/usr/share/tesseract-ocr/5/tessdata") / f"{lang}.traineddata")
            for lang in ("fas", "eng")
        },
    )
    save(report, "generate")
    started = time.monotonic()
    env = {k: v for k, v in os.environ.items() if k != "KADR_TEST_PG_ADMIN"}
    env.update(PYTHONHASHSEED="0", SOURCE_DATE_EPOCH="1735689600")
    subprocess.run(
        [BASE / "generator/bin/python", guides.JOB / "corpus.py", split, CASES],
        env=env, check=True, timeout=480, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    report["generation_seconds"] = round(time.monotonic() - started, 2)
    save(report, "harness")
    # Discover the same fixtures and AnyIO backend as Kadr's integration suite.
    # Add only a transient collection entry to this disposable checkout.
    entry = TREE / "apps/api/tests/integration/test_public_benchmark.py"
    with entry.open("x") as wrapper:
        wrapper.write("from benchmark import pytestmark, test_public_intake\n")
    started = time.monotonic()
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=short", "--junitxml", BASE / "harness.xml",
             "-c", "pyproject.toml", entry],
            env={**os.environ, "PYTHONPATH": os.pathsep.join(map(str, [
                guides.JOB, TREE, TREE / "apps/api/tests/integration",
            ]))},
            cwd=TREE, timeout=1500, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    finally:
        entry.unlink()
    report = json.loads(OUT.read_bytes())
    report["harness_seconds"] = round(time.monotonic() - started, 2)
    report["harness_exit"] = result.returncode
    if result.returncode and (BASE / "harness.xml").is_file():
        from xml.etree import ElementTree as ET

        tree = ET.parse(BASE / "harness.xml")
        # Do not export request data, tracebacks, environment or generated records.
        for tag in ("failure", "error", "skipped"):
            for problem in tree.iter(tag):
                lines = (problem.text or "") + "\n" + problem.get("message", "")
                report["harness_problem"] = {
                    "kind": tag,
                    "causes": [phrase for phrase in (
                        "fixture", "ScopeMismatch", "async generator", "timeout", "timed out",
                        "No module named", "TaskGroup", "closed", "already running",
                        "different loop", "concurrently", "Permission denied", "unhandled",
                        "Missing", "not found", "could not connect", "not installed",
                        "Trio", "asyncio", "Connection refused", "already exists", "cancelled",
                        "async def functions are not natively supported",
                    ) if phrase.lower() in lines.lower()],
                    "locations": re.findall(r"([a-zA-Z_][a-zA-Z_0-9]*[.]py:[0-9]+)", lines)[-6:],
                    "classes": sorted(set(re.findall(r"\b[A-Z][a-zA-Z]*(?:Exception|Error)\b", lines)))[:4],
                }
    complete = result.returncode == 0 and report["stage"] == "measured" and bool(report.get("checks"))
    report["passed"] = complete and all(report["checks"].values())
    save(report, "finished" if complete else report["stage"])
    print("Kadr", split, "stage", report["stage"], "checks", report.get("checks", {}))
    if not report["passed"]:
        raise SystemExit("The benchmark was incomplete or did not meet all thresholds")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("fetch", "check"))
    parser.add_argument("split", choices=SPLITS)
    args = parser.parse_args()
    runtime = json.loads((guides.OUT / "runtime.json").read_bytes())
    require(runtime["task"] == "benchmark" and runtime.get("opensandbox"), "sandbox")
    products = json.loads((guides.JOB / "products.json").read_bytes())
    revision = json.loads((guides.JOB / "revisions.json").read_bytes())["kadr"]
    require(products["kadr"]["chart"] == "kadr" and re.fullmatch("[a-f0-9]{40}", revision), "source")
    (fetch if args.phase == "fetch" else check)(args.split, revision)


if __name__ == "__main__":
    main()
else:
    import pytest

    pytestmark = [pytest.mark.anyio, pytest.mark.integration]

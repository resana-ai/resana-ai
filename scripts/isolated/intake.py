"""Run selected public Kadr regressions and export aggregate results only."""

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import guides

TREE = Path("/work/intake")
PIN = Path("/work/.intake-revision")
UNIT = (
    "apps/intake/tests",
    "apps/api/tests/unit/test_duplicate_evidence.py",
    "apps/platform/tests/unit/test_document_mobiles.py",
    "apps/platform/tests/unit/test_document_raster.py",
)
INTEGRATION = tuple(
    f"apps/api/tests/integration/test_{target}"
    for target in (
        "candidate_merges.py",
        "applicant_identity.py",
        "contact_review.py",
        "namesake_review.py",
        "zip_receipts.py",
        "platform_documents.py::test_pdf_and_rtf_resumes_are_read",
        "platform_documents.py::test_scanned_and_photographed_resumes_are_read",
        "channels_and_sources.py::test_zip_import_reports_rows",
        "inbox_visibility.py",
        "search.py",
    )
)

# Minimum parametrized case counts prevent an older revision or partial collection
# from silently satisfying this job. Skip markers are checked separately.
REQUIRED = {
    "unit": {
        "test_dashes_separate_complete_labeled_work_fields": 32,
        "test_ambiguous_labeled_dash_rows_cannot_supply_work_history": 9,
        "test_dash_rows_keep_neighboring_jobs_and_do_not_replace_supplied_fields": 1,
        "test_exact_english_entry_belongs_to_the_declared_work_section": 1,
        "test_preserve_labeled_scan_columns_on_legacy_profiles": 1,
        "test_layout_mobile_requires_visible_full_digit_run_on_the_same_page": 1,
        "test_large_image_only_resume_still_enters_the_real_ocr_pipeline": 2,
        "test_system_font_mobile_is_review_only": 6,
        "test_english_crop_can_supply_one_missing_address_for_review": 2,
    },
    "integration": {
        "test_merging_people_who_applied_to_the_same_job": 1,
        "test_scan_opens_a_single_review_without_linking_or_reopening": 3,
        "test_parse_failure_rolls_back_application_and_retry_commits_once": 1,
        "test_pdf_and_rtf_resumes_are_read": 1,
        "test_scanned_and_photographed_resumes_are_read": 1,
        "test_zip_import_reports_rows": 1,
        "test_agent_directory_and_inbox_match_visible_pages": 1,
        "test_every_job_and_candidate_is_searched": 1,
        "test_candidate_codes_keep_digits_alongside_transliterated_names": 1,
        "test_candidate_codes_are_not_redirected_to_phone_lookup": 1,
    },
}


def run_suite(group, targets):
    print(f"Running Kadr {group} tests", flush=True)
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "tests.xml"
        coverage = Path(tmp) / "coverage.json"
        env = {
            "HOME": tmp,
            "TMPDIR": tmp,
            "PATH": os.environ["PATH"],
            "LANG": "C.UTF-8",
            "TZ": "UTC",
            "PYTHONDONTWRITEBYTECODE": "1",
            "OMP_THREAD_LIMIT": "1",
            "OPENBLAS_NUM_THREADS": "1",
        }
        args = [sys.executable, "-m", "pytest", "-q", "--tb=short", "--junitxml", report]
        if group == "unit":
            args += [
                "--cov=kadr_intake.resume_fields",
                "--cov-branch",
                f"--cov-report=json:{coverage}",
            ]
        else:
            env["KADR_TEST_PG_ADMIN"] = os.environ["KADR_TEST_PG_ADMIN"]
        result = subprocess.run(
            [*args, *targets],
            cwd=TREE,
            env=env,
            timeout=1200,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
        )
        if not report.is_file():
            raise RuntimeError(f"Kadr {group} produced no test report (exit {result.returncode})")
        cases = ET.parse(report).findall(".//testcase")
        counts = Counter()
        failed = set()
        for case in cases:
            name = case.get("name", "").split("[", 1)[0]
            if any(child.tag in {"failure", "error", "skipped"} for child in case):
                if group == "unit" and name in {
                    "test_exact_work_heading_allows_two_ocr_confirmations_only_inside_its_section",
                    "test_preserve_dates_first_when_the_two_printed_dots_look_like_digits",
                }:
                    # Show only file names, line numbers and exception types on synthetic cases.
                    for item in case:
                        if item.tag in ("error", "failure"):
                            sites = re.findall(r"([a-z_0-9]+\.py:\d+)", item.text or "")
                            reason = (item.get("message") or "").split(":")[0].split(" ")[0]
                            print("unit diagnostic", name, sites[-6:],
                                  reason if re.fullmatch("[A-Za-z]{1,32}", reason) else "-")
                failed.add(name if re.fullmatch(r"test_[a-z0-9_]+", name) else "collection")
            else:
                counts[name] += 1
        required = REQUIRED[group]
        missing = [key for key, minimum in required.items() if counts[key] < minimum]
        if failed or missing or result.returncode:
            raise RuntimeError(
                f"Kadr {group} exit {result.returncode}, failed or skipped {sorted(failed)}, "
                f"missing cases {missing}"
            )
        stats = {
            "passed": len(cases),
            "skipped": 0,
            "seconds": round(time.monotonic() - started, 2),
            "required_cases": {name: counts[name] for name in required},
        }
        if group == "unit":
            data = json.loads(coverage.read_text())
            (totals,) = (
                file["summary"]
                for path, file in data["files"].items()
                if path.endswith("kadr_intake/resume_fields.py")
            )
            if not totals["num_branches"] or totals["percent_covered"] < 85:
                raise RuntimeError("Expected branch coverage and at least 85% on the résumé parser")
            stats["resume_fields_coverage"] = totals
        print(f"Kadr {group} passed {len(cases)} cases", flush=True)
        return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("fetch", "check"))
    phase = parser.parse_args().phase
    products = json.loads((guides.JOB / "products.json").read_text())
    revision = json.loads((guides.JOB / "revisions.json").read_text())["kadr"]
    if products["kadr"]["chart"] != "kadr" or not re.fullmatch("[a-f0-9]{40}", revision):
        raise ValueError("Expected a public Kadr source revision")
    if phase == "fetch":
        guides.ROOT.mkdir(exist_ok=True)
        guides.fetch("kadr", revision, TREE)
        PIN.write_text(revision)
        return
    if PIN.read_text() != revision or Path.cwd() != TREE:
        raise ValueError("Kadr checkout does not match the requested revision")
    languages = subprocess.check_output(["tesseract", "--list-langs"], text=True).splitlines()
    if not {"eng", "fas"}.issubset(languages):
        raise RuntimeError("Tesseract requires both eng and fas")
    unit = UNIT
    integration = INTEGRATION
    contacts = "apps/api/tests/unit/test_identity_contacts.py"
    evidence = "apps/api/tests/integration/test_identity_evidence.py"
    if (TREE / contacts).is_file() or (TREE / evidence).is_file():
        # When this pair lands both halves are mandatory.
        unit += (contacts,)
        integration += (evidence,)
    receipt = {
        "repository": "resana-ai/kadr",
        "revision": revision,
        "uv_lock_sha256": guides.digest(TREE / "uv.lock"),
        "python": platform.python_version(),
        "postgresql": subprocess.check_output(["psql", "--version"], text=True).strip(),
        "tesseract": subprocess.check_output(["tesseract", "--version"], text=True).splitlines()[0],
        "languages_installed": ["eng", "fas"],
        "scope": "Public regression fixtures only. No corpus accuracy or capacity measurement.",
        "unit": run_suite("unit", unit),
        "integration": run_suite("integration", integration),
        "finished": datetime.now(UTC).isoformat(),
    }
    (guides.OUT / "intake.json").write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()

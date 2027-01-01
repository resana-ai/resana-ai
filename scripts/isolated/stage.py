"""Stage public inputs on the runner. The sandbox gets no Git or GitHub credentials."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "scripts/isolated"
BUNDLE = Path(os.environ["RUNNER_TEMP"]) / "payload"
JOB = BUNDLE / "job"
PRODUCTS = json.loads((ROOT / "scripts/products.json").read_bytes())
STABLE = re.compile(r"v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)", re.ASCII)


def pin(repo, ref="refs/heads/main"):
    url = f"https://github.com/resana-ai/{repo}.git"
    for attempt in range(3):
        try:
            lines = subprocess.check_output(
                ["git", "ls-remote", "--exit-code", url, ref, ref + "^{}"], timeout=45, text=True
            ).splitlines()
            refs = {key: sha for sha, key in (line.split() for line in lines)}
            revision = refs.get(ref + "^{}", refs[ref])
            if not re.fullmatch("[a-f0-9]{40}", revision):
                raise ValueError("Expected a full commit ID")
            return revision
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if attempt == 2:
                raise


def snapshot(repo, suffix, endpoint):
    # Take public snapshots outside the sandbox to avoid shared anonymous rate limits.
    api = subprocess.run(
        ["gh", "api", f"repos/resana-ai/{repo}/{endpoint}"],
        stdout=subprocess.PIPE,
        timeout=60,
    )
    if api.returncode:
        print(f"Requesting {repo} metadata directly inside OpenSandbox instead")
        return
    (JOB / "meta" / f"{repo}{suffix}.json").write_bytes(api.stdout)


def scripts(task):
    for suffix in (".sh", ".py"):
        shutil.copyfile(SOURCE / (task + suffix), JOB / (task + suffix))


def packages(pairs):
    if not 1 <= len(pairs) <= 6:
        raise ValueError("Provide one to six repo=vX.Y.Z releases")
    selected = {}
    for pair in pairs:
        repo, _, tag = pair.partition("=")
        if repo not in PRODUCTS or repo in selected or not STABLE.fullmatch(tag):
            raise ValueError("Expected unique product names and stable release tags")
        selected[repo] = tag
    scripts("packages")
    (JOB / "request.json").write_text(json.dumps(selected))
    (JOB / "meta").mkdir()
    for repo, tag in selected.items():
        commit = pin(repo, "refs/tags/" + tag)
        snapshot(repo, "", f"releases/tags/{tag}")
        snapshot(repo, ".runs", f"actions/runs?head_sha={commit}&event=push&per_page=100")
    shutil.copyfile(shutil.which("cosign"), JOB / "cosign")
    for file in ("catalog.py", "test_catalog.py"):
        shutil.copyfile(ROOT / "scripts" / file, JOB / file)
    for file in ("releases.json", "PACKAGES.md", "scripts/products.json"):
        (BUNDLE / file).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / file, BUNDLE / file)
    marks = BUNDLE / "assets/marks"
    marks.mkdir(parents=True)
    for product in PRODUCTS.values():
        file = product["chart"] + ".png"
        shutil.copyfile(ROOT / "assets/marks" / file, marks / file)


def preview(revisions, pairs, *, prompts=False):
    """Limit candidate commits to manual inputs one revision above public main."""
    used = set()
    for pair in pairs:
        repo, _, sha = pair.partition("=")
        if repo not in revisions or repo in used or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ValueError("Expected one full guide revision per product")
        raw = subprocess.check_output(
            ["gh", "api", f"repos/resana-ai/{repo}/commits/{sha}"], timeout=45
        )
        commit = json.loads(raw)
        parents = [p["sha"] for p in commit["parents"]]
        if commit["sha"] != sha or parents != [revisions[repo]]:
            raise ValueError(f"The preview for {repo} must be based directly on current main")
        files = commit["files"]
        if not 1 <= len(files) <= 72:
            raise ValueError("Unexpected number of changed manual inputs")
        for item in files:
            name = item["filename"]
            if prompts:
                permitted = {
                    "kadr": {f"prompts/kadr/{p}/prompt.yaml" for p in (
                        "job_writer", "field_reader", "job_brief", "field_writer", "earlier_match", "inclusive_check",
                        "report_writer", "automation_writer", "evidence_extractor", "debrief_summary", "channel_adapter",
                        "message_drafter", "rejection_drafter", "criteria_suggester",
                    )},
                    "ahanroba": {"prompts/ahanroba/ooo_date_extractor.yaml", "prompts/ahanroba/reply_classifier.yaml"},
                    "tik": {f"prompts/tik/{p}.json" for p in (
                        "match-employer-name", "redact-sensitive", "explain-discrepancy", "summarize-references",
                    )},
                    "sohbat": {f"prompts/sohbat/{p}.v1.json" for p in (
                        "kit.lint_fairness", "conductor.select_probe", "copilot.summary", "kit.draft_from_jd",
                        "copilot.scorecard_draft", "evaluator.score_competency", "evaluator.practice_feedback",
                        "practice.job_template",
                    )},
                    "shafaf": {f"prompts/shafaf/{p}.yaml" for p in (
                        "extract-ad-salary", "moderate-response", "moderate-review", "normalize-role",
                        "anonymize-rewrite", "summarize-company",
                    )},
                    "tavan": {f"apps/api/src/tavan_api/prompts/{p}.yaml" for p in (
                        "bias-lint", "draft-item", "grade-essay", "suggest-components",
                    )},
                }
                if item["status"] != "modified" or name not in permitted.get(repo, ()):
                    raise ValueError("The inference preview only accepts selected registered prompt files")
                continue
            common = name == ".github/scripts/check_readmes.py"
            manual = repo == "resana-core" and re.fullmatch(
                r"scripts/(?:(?:guides|examples|manual-notes)/[a-z-]+[.]json|"
                r"manual(?:-art)?[.]js|manual[.]css|fieldbook[.]yaml|product-guides[.]yaml|"
                r"reader-openings[.]json|repository_guides[.]py)|tests/unit/test_repository_guides[.]py",
                name,
            )
            if item["status"] != "modified" or not (manual or common):
                raise ValueError(f"Expected edits to existing guide inputs only for {repo}")
        used.add(repo)
        revisions[repo] = sha


def journeys(pairs):
    """Pin previously reviewed paths. Never load a candidate on the GitHub runner."""
    if not 1 <= len(pairs) <= 10:
        raise ValueError("Specify one to ten journeys as repo=main or repo=commit")
    cases = json.loads((SOURCE / "journeys.json").read_bytes())
    scripts("journeys")
    for file in ("guides.py", "theme.py", "refine.py", "generate_tools.py", "generate_catalog.py"):
        shutil.copyfile(SOURCE / file, JOB / file)
    selected = {}
    core = None
    for pair in pairs:
        key, _, target = pair.partition("=")
        if key in selected or key not in cases:
            raise ValueError("Unknown or duplicate journey")
        case = cases[key]
        if key == "core-navigation":
            if target != "main" or case["product"] != "resana-core":
                raise ValueError("Core navigation requires public main")
            shutil.copyfile(SOURCE / "team_landing.py", JOB / "team_landing.py")
        repo = case.get("product", key)
        if repo not in PRODUCTS:
            raise ValueError("Unknown product")
        base = pin(repo)
        record = {**case, "base": base, "revision": base}
        if target != "main":
            if not re.fullmatch("[a-f0-9]{40}", target):
                raise ValueError("Use main or a full preview commit")
            commit = json.loads(subprocess.check_output(
                ["gh", "api", f"repos/resana-ai/{repo}/commits/{target}"], timeout=50,
            ))
            if commit["sha"] != target or [p["sha"] for p in commit["parents"]] != [base]:
                raise ValueError(f"Refresh the {repo} preview against current main")
            names = {f["filename"] for f in commit["files"]}
            if (not names <= set(case["tests"] + case["source"])
                    or not names.intersection(case["tests"]) or not names.intersection(case["source"])
                    or any(f["status"] not in {"added", "modified"} for f in commit["files"])):
                raise ValueError(f"Recheck reviewed application and regression paths for {repo}")
            record.update(revision=target, changed=sorted(names))
        if key in {"masir-quiet", "jooya-letter", "jaryan-schema", "ahanroba-confirm"}:
            core = core or pin("resana-core")
            record["toolsCore"] = core
        print(repo, record["base"], record["revision"])
        selected[key] = record
    (JOB / "journeys.json").write_text(json.dumps(selected, indent=2))


def workflow_revisions(task, pairs, revisions):
    """Only replay reviewed files in an isolated copy, never on the Actions host."""
    assignments = {
        "hire-nav": {"niroo-styles", "niroo-weight", "niroo-owner", "niroo-weight+niroo-owner",
                     "niroo-weight+niroo-owner+niroo-projection", "core-niroo-phone"},
        "shared-nav": {"vaght-preview", "tik-invitation", "tik-back", "tik-invitation+tik-back",
                       "tik-period", "tik-notice-link+tik-notice-reply",
                       "tik-notice-link+tik-notice-reply+tik-period"},
        "team-nav": {"fori-delivery", "fori-explanations", "fori-delivery+fori-explanations"},
        "applicant-nav": {"kadr-routing"},
        "career": {"masir-dialog", "jaryan-dialog", "jooya-dialog"},
        "talent-nav": {"separ-dialog", "vitrin-dialog", "tajrobe-dialog"},
        "career-model": {"jaryan-schema", "core-refine", "jooya-letter", "masir-quiet",
                         "core-schemas", "core-refine+core-schemas",
                         "core-refine+core-schemas+core-reminders", "core-schemas+core-reminders"},
    }
    allowed = assignments[task]
    cases = json.loads((SOURCE / "journeys.json").read_bytes())
    used = set()
    for pair in pairs:
        key, _, sha = pair.partition("=")
        if key not in allowed or not re.fullmatch("[a-f0-9]{40}", sha):
            raise ValueError("Supply a reviewed case name and full commit for the selected task")
        group = [cases[name] for name in key.split("+")]
        repo, = {case["product"] for case in group}
        if repo not in revisions or repo in used:
            raise ValueError("Unknown or duplicate project")
        used.add(repo)
        entry = json.loads(subprocess.check_output(
            ["gh", "api", f"repos/resana-ai/{repo}/commits/{sha}"], timeout=45,
        ))
        if entry["sha"] != sha or [p["sha"] for p in entry["parents"]] != [revisions[repo]]:
            raise ValueError("Rebase the reviewed files on the current main revision")
        files = {f["filename"] for f in entry["files"]}
        known = {name for case in group for name in case["source"] + case["tests"]}
        if (not files <= known
                or not all(files.intersection(case[part]) for case in group for part in ("source", "tests"))
                or any(f["status"] not in {"added", "modified"} for f in entry["files"])):
            raise ValueError("The preview contains unreviewed changes")
        revisions[repo] = sha


def intake_revision(pairs, base):
    if not pairs:
        return base
    if len(pairs) != 1 or not re.fullmatch("kadr=[0-9a-f]{40}", pairs[0]):
        raise ValueError("Expected a single Kadr intake candidate")
    target = pairs[0].split("=")[1]
    data = json.loads(subprocess.check_output(
        ["gh", "api", f"repos/resana-ai/kadr/commits/{target}"], timeout=45,
    ))
    if data["sha"] != target or [p["sha"] for p in data["parents"]] != [base]:
        raise ValueError("Rebase the intake candidate on the selected main commit")
    source = (
        r"(?:apps/intake/src/kadr_intake/(?:image_resume|image_contacts|resume_fields|work_block|printed_years|printed_job|printed_rows|ocr|handler|ocr_scan)|"
        r"apps/platform/src/kadr_platform/services/(?:documents|ocr_scan)|"
        r"apps/api/src/kadr_api/services/(?:candidates|duplicates)|"
        r"apps/api/src/kadr_api/api/internal|packages/py-common/src/kadr_common/ocr_scan|"
        r"apps/(?:intake|platform|api)/tests/(?:unit/|integration/)?test_[a-z_]+)[.]py"
    )
    if not 1 <= len(data["files"]) <= 25 or any(
        item["status"] not in {"modified", "added"} or not re.fullmatch(source, item["filename"])
        for item in data["files"]
    ):
        raise ValueError("Unexpected files in the intake preview")
    return target


def main():
    task = os.environ["TASK"]
    pairs = os.environ.get("RELEASES", "").split()
    previews = os.environ.get("PREVIEWS", "").split()
    budget = os.environ.get("LIGHTHOUSE") == "true"
    if budget and task != "hire-nav":
        raise ValueError("Select hire-nav for Niroo Lighthouse measurements")
    if previews and task not in {"screens", "guides", "journeys", "intake", "benchmark", "public",
                                 "inference", "hire-nav", "shared-nav", "applicant-nav", "career", "career-model",
                                 "team-nav", "talent-nav"}:
        raise ValueError("This task does not accept previews")
    if task != "packages" and pairs:
        raise ValueError("Release tags only apply to the packages task")
    if len(PRODUCTS) != 18 or not all(re.fullmatch(r"[a-z][a-z0-9-]*", n) for n in PRODUCTS):
        raise ValueError("Unexpected registry")
    JOB.mkdir(parents=True)
    shutil.copyfile(SOURCE / "verify.sh", JOB / "verify.sh")
    shutil.copyfile(ROOT / "scripts/products.json", JOB / "products.json")
    if task == "journeys":
        journeys(previews)
    elif task == "public":
        if not 1 <= len(previews) <= 5:
            raise ValueError("Choose one to five public web products")
        products = []
        for pair in previews:
            repo, _, target = pair.partition("=")
            if (repo in products or repo not in PRODUCTS
                    or repo == "resana-core" or target != "main"):
                raise ValueError("Public page checks use each Next app at its main revision")
            products.append(repo)
        scripts("public")
        for name in ("guides.py", "refine.py", "theme.py", "public_pages.py"):
            shutil.copyfile(SOURCE / name, JOB / name)
        with ThreadPoolExecutor(max_workers=3) as pool:
            revisions = dict(zip(products, pool.map(pin, products), strict=True))
        (JOB / "revisions.json").write_text(json.dumps(revisions, indent=2))
        print(json.dumps(revisions, indent=2))
    elif task in {"shared-nav", "hire-nav", "talent-nav", "hire-panels", "shared-panels", "team-nav", "applicant-nav", "guest-nav"}:
        for name in ("guides.py", "theme.py", "refine.py"):
            shutil.copyfile(SOURCE / name, JOB / name)
        if task == "shared-nav":
            scripts("shared_nav")
            for name in ("journeys.py", "shared_fixture.py", "shared_views.py", "tik_candidate.py", "tik_notice.py"):
                shutil.copyfile(SOURCE / name, JOB / name)
            products = ("resana-core", "tik", "vaght")
        else:
            (JOB / "career").mkdir()
            for name in ("runner.py", "product_build.py", "progress.py"):
                shutil.copyfile(SOURCE / "career" / name, JOB / "career" / name)
            folder, views, products = {
                "hire-nav": ("hire-nav", "hire_views.py", ("resana-core", "niroo")),
                "talent-nav": ("talent_nav", "talent_views.py", ("resana-core", "vitrin", "separ", "tajrobe")),
                "hire-panels": ("hire_panels", "panel_views.py", ("resana-core", "kadr", "ahanroba", "pazir")),
                "shared-panels": ("shared_panels", "panel_views.py", ("resana-core", "tavan", "sohbat", "shafaf")),
                "guest-nav": ("guest_nav", "guest_views.py", ("resana-core", "tavan", "sohbat")),
                "applicant-nav": ("applicant_nav", "applicant_views.py", ("resana-core", "pazir", "kadr")),
                "team-nav": ("team_nav", "team_views.py", ("resana-core", "fori", "moaref")),
            }[task]
            (JOB / folder).mkdir()
            extra = {
                "hire-nav": ("web_budget.py",),
                "applicant-nav": ("seed.py",),
                "team-nav": ("apply_fixture.py", "apply_views.mjs"),
                "guest-nav": ("assessment.py", "conductor.py", "interview.py"),
            }
            for name in ("exercise.py", views, "launch.py", "receipt.py", "run.sh", *extra.get(task, ())):
                shutil.copyfile(SOURCE / folder / name, JOB / folder / name)
            if budget:
                (JOB / folder / "lighthouse").touch(exist_ok=False)
        with ThreadPoolExecutor(max_workers=3) as pool:
            revisions = dict(zip(products, pool.map(pin, products), strict=True))
        if previews:
            workflow_revisions(task, previews, revisions)
        (JOB / "revisions.json").write_text(json.dumps(revisions, indent=2))
        print(json.dumps(revisions, indent=2))
    elif task in {"registry", "inference"}:
        if task == "inference":
            suite = os.environ.get("INFERENCE_SUITE") or "kadr"
            if suite not in {"kadr", "hire", "shared", "absence", "guided",
                             "shared-assess", "shared-screen", "shared-voices", "shared-scores", "shared-drafts",
                             "hire-refs", "hire-records", "hire-copy", "hire-criteria", "hire-welcome"}:
                raise ValueError("Unknown inference suite")
            (JOB / "inference-suite").write_text(suite)
            for name in ("inference.py", "core_inference.py", "absence_cases.py", "guided_cases.py",
                         "shared_cases.py", "hire_cases.py"):
                shutil.copyfile(SOURCE / name, JOB / name)
        for name in ("guides", "theme", "refine", "journeys", "registry", "registry_exports",
                     "registry_fixtures", "registry_test"):
            shutil.copyfile(SOURCE / (name + ".py"), JOB / (name + ".py"))
        shutil.copyfile(SOURCE / "journeys.sh", JOB / "journeys.sh")
        products = ("resana-core", "ahanroba", "fori", "kadr", "moaref", "niroo",
                    "pazir", "shafaf", "sohbat", "tavan", "tik")
        with ThreadPoolExecutor(max_workers=3) as pool:
            revisions = dict(zip(products, pool.map(pin, products), strict=True))
        if task == "inference" and previews:
            preview(revisions, previews, prompts=True)
        (JOB / "revisions.json").write_text(json.dumps(revisions, indent=2))
        print(json.dumps(revisions, indent=2))
    elif task in {"career", "career-model"}:
        if task == "career-model":
            suite = os.environ.get("CAREER_SUITE") or "jaryan"
            if suite not in {"jooya", "jaryan", "masir", "all"}:
                raise ValueError("Unknown career product")
            (JOB / "career-model-suite").write_text(suite)
            for name in ("inference.py", "registry.py", "registry_exports.py", "journeys.py",
                         "career_model.py", "model_cases.py", "model_turn.py"):
                shutil.copyfile(SOURCE / name, JOB / name)
        for name in ("guides.py", "refine.py", "theme.py", "career.py"):
            shutil.copyfile(SOURCE / name, JOB / name)
        (JOB / "career").mkdir()
        for path in (SOURCE / "career").iterdir():
            if (path.is_file() and not path.is_symlink()
                    and re.fullmatch(r"(?:[a-z_]+[.]py|run[.]sh)", path.name)):
                shutil.copyfile(path, JOB / "career" / path.name)
        products = ("resana-core", "jaryan", "masir", "jooya")
        with ThreadPoolExecutor(max_workers=3) as pool:
            revisions = dict(zip(products, pool.map(pin, products), strict=True))
        if previews:
            workflow_revisions(task, previews, revisions)
        (JOB / "revisions.json").write_text(json.dumps(revisions, indent=2))
        print(json.dumps(revisions, indent=2))
    elif task == "packages":
        packages(pairs)
    elif task in {"intake", "benchmark"}:
        scripts(task)
        shutil.copyfile(SOURCE / "guides.py", JOB / "guides.py")
        revisions = {"kadr": intake_revision(previews, pin("kadr"))}
        if task == "benchmark":
            sample = os.environ.get("SAMPLE", "development")
            candidate = os.environ.get("CANDIDATE", "")
            if previews and sample != "development":
                raise ValueError("Holdouts must use a published main revision")
            if sample not in {"development", "holdout", "confirmation"}:
                raise ValueError("Unknown sample")
            if (candidate or sample != "development") and candidate != revisions["kadr"]:
                raise ValueError("Freeze the benchmark candidate at the current public Kadr revision")
            shutil.copyfile(SOURCE / "corpus.py", JOB / "corpus.py")
            if sample == "development":
                for module in ("shapes.py", "scan_contacts.py", "work_years.py", "ocr_models.py", "form_survey.py", "company_survey.py"):
                    shutil.copyfile(SOURCE / module, JOB / module)
            (JOB / "sample").write_text(sample + "\n")
        (JOB / "revisions.json").write_text(json.dumps(revisions))
        print(json.dumps(revisions))
    elif task in {"guides", "screens", "theme"}:
        if task == "theme":
            scripts("theme")
            shutil.copyfile(SOURCE / "refine.py", JOB / "refine.py")
            shutil.copyfile(SOURCE / "guides.py", JOB / "guides.py")
        else:
            scripts("guides")
            if task == "screens":
                scripts("screens")
                shutil.copyfile(SOURCE / "reader_checks.py", JOB / "reader_checks.py")
        with ThreadPoolExecutor(max_workers=3) as pool:
            revisions = dict(zip(PRODUCTS, pool.map(pin, PRODUCTS), strict=True))
        preview(revisions, previews)
        (JOB / "revisions.json").write_text(json.dumps(revisions, indent=2))
        print(json.dumps(revisions, indent=2))
    elif task != "runtime":
        raise ValueError("Unknown verification task")


if __name__ == "__main__":
    main()

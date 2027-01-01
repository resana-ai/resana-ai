"""Assemble the public manuals from pinned GitHub exports in a disposable sandbox."""

import argparse
import base64
import gzip
import hashlib
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

JOB = Path("/work/job")
ROOT = Path("/work/guides")
OUT = Path("/work/output")
CORE = ROOT / "resana-core-temp"
SCRIPTS = CORE / "scripts"
ZIP = CORE / "docs/Resana-guides.zip"
PINS = ROOT / ".revisions.json"
TESTS = ("reference_guides", "product_walkthroughs", "feature_examples", "repository_guides")


def fetch(slug, revision, destination):
    print(f"Fetching {slug} {revision}", flush=True)
    url = f"https://codeload.github.com/resana-ai/{slug}/tar.gz/{revision}"
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        archive = Path(tmp) / "source.tgz"
        subprocess.run(
            [
                "curl", "--disable", "--fail", "--silent", "--show-error",
                "--retry", "3", "--connect-timeout", "20", "--max-time", "300",
                "--output", archive, url,
            ],
            check=True,
        )
        source = Path(tmp) / f"{slug}-{revision}"

        def checked(member, path):
            if member.name.split("/")[0] != source.name:
                raise ValueError(f"Unexpected archive root for {slug}")
            return tarfile.data_filter(member, path)

        with tarfile.open(archive, "r:gz") as package:
            package.extractall(tmp, filter=checked)
        source.rename(destination)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def outputs(code):
    from build_reference import PRODUCTS, handbook
    from guide_figures import BADGE_ART, TOPICS, filename
    from product_guides import reference, repo_name, viewer
    from repository_guides import LANGUAGES, SECTIONS

    repo = ROOT / repo_name(code)
    ref = repo / viewer(code)
    suite = CORE / viewer("core")
    yield repo / "README.md"
    yield repo / "docs/explore.html"
    yield ref / "manual.css"
    yield ref / "manual.js"
    yield suite / f"guide-{code}.html"
    if code != "core":
        yield ref / "guide.html"
    for folder in {ref, suite}:
        for suffix in ("", "-workspace"):
            yield folder / "previews" / f"{code}{suffix}.png"

    # Talent owns its catalogues. Only Core, Hire and Shared refresh the handbook.
    if code in PRODUCTS:
        chapters, _ = handbook(code)
        yield suite / f"{code}.js"
        if code != "core":
            yield ref / "catalog.js"
            yield ref.parents[1] / "src/components/feature-chapters.ts"
    else:
        chapters = reference(code)["meta"]["handbook"]

    docs = repo / "docs/guide"
    for lang in LANGUAGES:
        for page in SECTIONS + (("products",) if code == "core" else ()):
            yield docs / lang / f"{page}.md"
    for badge in BADGE_ART:
        yield docs / "badges" / f"{badge}.svg"
    for topic in [*TOPICS, *(f"guide/{row['id']}" for row in chapters)]:
        yield docs / "figures" / filename(topic)
    if code == "core":
        yield ZIP


def verify_links(repo):
    readme = (repo / "README.md").read_text()
    targets = re.findall(r'docs/guide/en/features\.md#(topic-[^)\s"]+)', readme)
    features = (repo / "docs/guide/en/features.md").read_text()
    if not targets or any(features.count(f'id="{target}"') != 1 for target in targets):
        raise ValueError(f"Missing or ambiguous feature links in {repo.name}/README.md")
    return len(targets)


def verify_zip(codes):
    with ZipFile(ZIP) as archive:
        names = set(archive.namelist())
        pages = {f"Resana/{code}-{lang}.html" for code in codes for lang in ("en", "fa")}
        if len(names) != len(archive.infolist()) or archive.testzip():
            raise ValueError("Duplicate or damaged offline guide entries")
        for name in ["Resana/index.html", *pages]:
            if not archive.getinfo(name).file_size:
                raise ValueError(f"Empty offline guide {name}")
        for code in codes:
            path = f"static/reference/{code}.js"
            if archive.read(f"Resana/{path}") != (CORE / "src/resana_core/web" / path).read_bytes():
                raise ValueError(f"Stale offline reference for {code}")
    return {"pages": len(pages), "sha256": digest(ZIP)}


def pack(files):
    # Do not export the workspace index. It links to materials outside the public repos.
    with (
        (OUT / "guides.tar.gz").open("wb") as stream,
        gzip.GzipFile("", "wb", compresslevel=6, fileobj=stream, mtime=0) as compressed,
        tarfile.open(mode="w", fileobj=compressed) as result,
    ):
        for path in sorted(files):
            if path.resolve() != path or not path.is_file() or not path.stat().st_size:
                raise ValueError(f"Invalid generated file {path.relative_to(ROOT)}")
            entry = tarfile.TarInfo(path.relative_to(ROOT).as_posix())
            entry.size = path.stat().st_size
            with path.open("rb") as source:
                result.addfile(entry, source)


def check_shared_menus():
    """Run the formatter from each Shared workspace's lock against Core's output."""
    import yaml

    versions = {}
    with tempfile.TemporaryDirectory() as tmp:
        for product in ("shafaf", "sohbat", "tavan", "tik", "vaght"):
            repo = ROOT / (product + "-temp")
            menu = repo / "apps/web/src/components/feature-chapters.ts"
            # pnpm can prepend a separate package-manager lock. The workspace
            # is the one document that actually pins the root formatter.
            with (repo / "pnpm-lock.yaml").open("rb") as stream:
                locks = [
                    doc for doc in yaml.safe_load_all(stream)
                    if isinstance(doc, dict)
                    and "prettier" in doc.get("importers", {}).get(".", {}).get("devDependencies", {})
                ]
            if len(locks) != 1:
                raise ValueError(f"Expected one workspace Prettier pin for {product}")
            lock = locks[0]
            version = lock["importers"]["."]["devDependencies"]["prettier"]["version"]
            if not re.fullmatch(r"3[.][0-9]+[.][0-9]+", version):
                raise ValueError("Expected a stable Prettier 3 release")
            expected = lock["packages"][f"prettier@{version}"]["resolution"]["integrity"]
            target = Path(tmp) / version
            archive = Path(tmp) / f"prettier-{version}.tgz"
            if not archive.exists():
                subprocess.run(
                    [
                        "curl", "--disable", "-fsS", "--retry", "3", "--max-time", "90",
                        f"https://registry.npmjs.org/prettier/-/prettier-{version}.tgz",
                        "--output", archive,
                    ],
                    check=True,
                )
            actual = base64.b64encode(hashlib.sha512(archive.read_bytes()).digest()).decode()
            if "sha512-" + actual != expected:
                raise ValueError(f"Prettier integrity mismatch for {product}")
            if not target.exists():
                with tarfile.open(archive, "r:gz") as package:
                    package.extractall(target, filter="data")
            formatted = subprocess.check_output(
                ["node", target / "package/bin/prettier.cjs", "--stdin-filepath", menu],
                input=menu.read_bytes(),
                cwd=repo,
            )
            if formatted != menu.read_bytes():
                raise ValueError(f"Generated {product} menu differs from Prettier {version}")
            versions[product] = version
    return versions


def build(products, revisions):
    if json.loads(PINS.read_text()) != revisions:
        raise ValueError("Workspace was fetched for different revisions")
    sys.path.insert(0, str(SCRIPTS))
    from product_guides import CONFIG, repo_name
    from readme_art.check_readmes import inventory

    codes = {
        slug: "core" if slug == "resana-core" else data["chart"]
        for slug, data in products.items()
    }
    if set(codes.values()) != set(CONFIG):
        raise ValueError("Product inventory differs from the guide configuration")
    files = {path for code in codes.values() for path in outputs(code)}
    before = {path: digest(path) for path in files if path.is_file()}

    def generate(script, *args):
        subprocess.run([sys.executable, SCRIPTS / script, *args], cwd=ROOT, check=True)

    generate("build_reference.py", "--refresh-guides", ".")
    generate("product_guides.py", ".")
    generate("repository_guides.py", ".", "--suite")
    generate("offline_guides.py", ZIP, "--workspace", ".")
    generate("repository_guides.py", ".", "--suite", "--check")

    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "pytest.xml"
        subprocess.run(
            [
                sys.executable, "-m", "pytest", "-q", "--junitxml", report,
                *(f"tests/unit/test_{name}.py" for name in TESTS),
            ],
            cwd=CORE,
            check=True,
        )
        cases = ET.parse(report).findall(".//testcase")
        if not cases or any(case.find("skipped") is not None for case in cases):
            raise ValueError("Expected all guide tests to run")

    menus = check_shared_menus()
    summary = {}
    for slug, code in codes.items():
        repo = ROOT / repo_name(code)
        count, images, issues = inventory(repo)
        if issues:
            raise ValueError(f"README inventory for {slug}: {issues}")
        local = [path for path in files if path.is_relative_to(repo)]
        summary[slug] = {
            "readmes": count,
            "images": len(images),
            "topic_links": verify_links(repo),
            "files": len(local),
            "changed": sum(digest(p) != before.get(p) for p in local),
        }
    offline = verify_zip(codes.values())
    OUT.mkdir(exist_ok=True)
    pack(files)
    result = {
        "revisions": revisions,
        "products": summary,
        "shared_menu_formatters": menus,
        "tests": {"suites": TESTS, "passed": len(cases)},
        "offline": offline,
        "files": len(files),
        "sha256": digest(OUT / "guides.tar.gz"),
    }
    (OUT / "guides.json").write_text(json.dumps(result, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["fetch", "build"])
    products = json.loads((JOB / "products.json").read_text())
    revisions = json.loads((JOB / "revisions.json").read_text())
    if len(products) != 18 or products.keys() != revisions.keys():
        raise ValueError("Expected exactly one commit per public repository")
    for slug, data in products.items():
        if not re.fullmatch("[a-z][a-z0-9-]*", slug) or not re.fullmatch(
            "[a-f0-9]{40}", revisions[slug]
        ):
            raise ValueError("Expected public repository names and full commit IDs")
        if data["chart"] != ("pazira" if slug == "pazir" else slug):
            raise ValueError(f"Unexpected product chart for {slug}")
    if parser.parse_args().phase == "fetch":
        ROOT.mkdir(exist_ok=True)
        for slug, data in products.items():
            folder = data["chart"] + ("" if data["area"] == "Talent" else "-temp")
            fetch(slug, revisions[slug], ROOT / folder)
        PINS.write_text(json.dumps(revisions))
    else:
        build(products, revisions)


if __name__ == "__main__":
    main()

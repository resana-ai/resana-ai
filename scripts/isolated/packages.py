"""Verify a batch of public releases and merge it into the existing directory."""

import hashlib
import json
import subprocess
import tarfile
import tempfile
from datetime import UTC, datetime
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlencode

import yaml

import catalog
from catalog import checked

JOB = Path(__file__).resolve().parent
OUTPUT = catalog.ROOT / "output"
ACCEPT = ", ".join(
    (
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    )
)


def unique(pairs):
    data = dict(pairs)
    checked(len(data) == len(pairs), "Duplicate key in input")
    return data


def github(repo, filename, endpoint):
    """Accept public API snapshots staged by the runner to avoid shared rate limits."""
    path = JOB / "meta" / filename
    if path.is_file():
        raw = path.read_bytes()
    else:
        raw = subprocess.check_output(
            [
                "curl", "--proto", "=https", "-fsS", "--max-time", "30", "--retry", "2",
                f"https://api.github.com/repos/resana-ai/{repo}/{endpoint}",
            ],
            timeout=110,
        )
    return json.loads(raw, object_pairs_hook=unique)


def check_source(repo, tag, revision):
    ref = f"refs/tags/{tag}"
    lines = subprocess.check_output(
        [
            "git", "ls-remote", "--exit-code", "--tags", f"{catalog.ORG}/{repo}.git",
            ref, ref + "^{}",
        ],
        text=True,
        timeout=60,
    ).splitlines()
    refs = {name: sha for sha, name in (line.split() for line in lines)}
    checked(
        ref in refs and refs.get(ref + "^{}", refs[ref]) == revision,
        f"Signed revision differs from {repo} {tag}",
    )
    runs = github(repo, f"{repo}.runs.json", f"actions/runs?head_sha={revision}&event=push&per_page=100")
    tagged = [
        run for run in runs["workflow_runs"]
        if run["head_branch"] == tag and run["event"] == "push"
        and run["head_sha"] == revision and run["repository"]["full_name"] == f"resana-ai/{repo}"
    ]
    checked(
        any(run["path"] in (".github/workflows/ci.yml", ".github/workflows/release.yml") for run in tagged)
        and all(run["status"] == "completed" and run["conclusion"] == "success" for run in tagged),
        f"Missing or unsuccessful tag workflow for {repo} {tag}",
    )


def check_release(path, repo, item):
    tag = item["tag"]
    release = github(repo, f"{repo}.json", f"releases/tags/{tag}")
    checked(
        release["tag_name"] == tag and release["html_url"] == item["release"]
        and release["draft"] is False and release["prerelease"] is False
        and datetime.fromisoformat(release["published_at"]).tzinfo is not None,
        f"Expected a published stable release for {repo} {tag}",
    )
    assets = {asset["name"]: asset for asset in release["assets"]}
    checked(
        len(assets) == len(release["assets"])
        and set(assets) == set(item["files"]) | {catalog.SUMS, catalog.BUNDLE},
        f"Asset list differs from signed release for {repo} {tag}",
    )
    for name, asset in assets.items():
        target = path / name
        with target.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        checked(
            asset["state"] == "uploaded" and asset["size"] == target.stat().st_size
            and asset["digest"] == f"sha256:{digest}"
            and asset["browser_download_url"] == f"{catalog.ORG}/{repo}/releases/download/{tag}/{name}",
            f"Release metadata mismatch for {repo}/{name}",
        )
    if repo not in {"resana-core", "jaryan"} or "openapi.json" in assets:
        spec = json.loads((path / "openapi.json").read_bytes())
        checked(spec.get("openapi") and spec.get("paths"), f"Missing OpenAPI paths for {repo}")
    return release["published_at"], sorted(assets)


def check_chart(path, repo, item):
    name = catalog.PRODUCTS[repo]["chart"]
    version = item["tag"][1:]
    archive = f"{name}-{version}.tgz"
    with tarfile.open(path / archive, "r:gz") as package:
        entry = package.getmember(f"{name}/Chart.yaml")
        checked(entry.isfile(), f"Missing chart metadata for {repo}")
        chart = yaml.safe_load(package.extractfile(entry))
    checked(
        chart["name"] == name and chart["version"] == chart["appVersion"] == version,
        f"Unexpected chart for {repo}",
    )
    labels = dict(source=f"{catalog.ORG}/{repo}", revision=item["revision"], version=version, url=item["release"])
    for key, value in labels.items():
        checked(chart["annotations"][f"org.opencontainers.image.{key}"] == value, f"Wrong {repo} chart {key}")
    return item["files"][archive]


def ghcr(path, **headers):
    connection = HTTPSConnection("ghcr.io", timeout=30)
    try:
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def inspect_manifest(repo, tag, pin, archive=None):
    """Probe each anonymous pull separately. A readable manifest must match its pin."""
    target, digest = pin.removeprefix("ghcr.io/").split("@")
    query = urlencode({"service": "ghcr.io", "scope": f"repository:{target}:pull"})
    try:
        status, body = ghcr(f"/token?{query}")
        if status == 200:
            token = json.loads(body)["token"]
            status, body = ghcr(
                f"/v2/{target}/manifests/{digest}", Accept=ACCEPT, Authorization=f"Bearer {token}"
            )
    except (OSError, HTTPException):
        return "unavailable"
    if status in (401, 403):
        return "requires authentication"
    if status != 200:
        return "unavailable"
    checked("sha256:" + hashlib.sha256(body).hexdigest() == digest, f"Registry digest mismatch for {pin}")
    manifest = json.loads(body)
    if archive:
        layers = [
            layer["digest"] for layer in manifest["layers"]
            if layer["mediaType"] == "application/vnd.cncf.helm.chart.content.v1.tar+gzip"
        ]
        checked(layers == [archive], f"OCI chart differs from signed archive for {repo}")
    else:
        architectures = {
            row["platform"]["architecture"] for row in manifest["manifests"]
            if row.get("platform", {}).get("os") == "linux"
        }
        checked({"amd64", "arm64"} <= architectures, f"Missing Linux platform for {pin}")
    subprocess.run(
        [
            "cosign", "verify", "--certificate-oidc-issuer", "https://token.actions.githubusercontent.com",
            "--certificate-identity", f"{catalog.ORG}/{repo}/.github/workflows/release.yml@refs/tags/{tag}",
            pin,
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=120,
    )
    return "public"


def verify(root, repo, tag):
    item = catalog.verify(root, repo, tag, download=True)
    path = root / repo / tag
    check_source(repo, tag, item["revision"])
    published, assets = check_release(path, repo, item)
    archive = check_chart(path, repo, item)
    registry = {key: inspect_manifest(repo, tag, pin) for key, pin in item["images"].items()}
    registry["helm"] = inspect_manifest(repo, tag, item["chart"], archive)
    return item, dict(
        product=repo, tag=tag, revision=item["revision"], release=item["release"],
        published=published, time=datetime.now(UTC).isoformat(),
        workloads=json.loads((path / "images.json").read_bytes())["workloads"],
        images=item["images"], helm=item["chart"], assets=assets,
        verifiedSignature=True, registry=registry,
    )


def main():
    checked(
        (JOB / "products.json").read_bytes() == (catalog.ROOT / "scripts/products.json").read_bytes(),
        "Product catalogs differ",
    )
    OUTPUT.mkdir(exist_ok=True)
    checked(
        not any(path.name != "runtime.json" for path in OUTPUT.iterdir()),
        "Unexpected files in package output directory",
    )
    request = json.loads((JOB / "request.json").read_bytes(), object_pairs_hook=unique)
    checked(isinstance(request, dict) and 1 <= len(request) <= 6, "Select one to six releases")
    for repo, tag in request.items():
        checked(repo in catalog.PRODUCTS and isinstance(tag, str), "Invalid product or tag")
        catalog.version(tag)
    old = json.loads(catalog.LOCK.read_bytes(), object_pairs_hook=unique)
    # The lockfile sorts keys alphabetically. Render in the published component order.
    for repo, item in old.items():
        targets = catalog.PRODUCTS[repo]["images"]
        checked(item["images"].keys() == targets.keys(), f"Unexpected image set for {repo}")
        item["images"] = {key: item["images"][key] for key in targets}
    checked(catalog.GUIDE.read_text() == catalog.render(old), "Inconsistent input directory")
    merged, receipts = old.copy(), {}
    with tempfile.TemporaryDirectory() as root:
        for repo, tag in request.items():
            print(f"Verifying {repo} {tag}")
            merged[repo], receipt = verify(Path(root), repo, tag)
            receipts[f"{repo}-{tag}.progress.verified.json"] = receipt
            print(repo, tag, "signed release verified", receipt["registry"])
    catalog.reconcile(old, merged)
    with tempfile.TemporaryDirectory(dir=OUTPUT) as stage:
        folder = Path(stage)
        for filename, receipt in receipts.items():
            (folder / filename).write_text(json.dumps(receipt, indent=2) + "\n")
        (folder / catalog.LOCK.name).write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n")
        (folder / catalog.GUIDE.name).write_text(catalog.render(merged))
        for path in folder.iterdir():
            path.rename(OUTPUT / path.name)


if __name__ == "__main__":
    main()

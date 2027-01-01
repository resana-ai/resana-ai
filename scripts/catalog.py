"""Build the package directory from verified, immutable GitHub release files."""

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRODUCTS = json.loads((ROOT / "scripts/products.json").read_text())
LOCK = ROOT / "releases.json"
GUIDE = ROOT / "PACKAGES.md"
ORG = "https://github.com/resana-ai"
REGISTRY = "ghcr.io/resana-ai/"
STABLE = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", re.ASCII)
SHA = re.compile(r"[a-f0-9]{64}")
SUMS = "checksums.sha256"
BUNDLE = "checksums.sigstore.json"


def version(tag):
    match = STABLE.fullmatch(tag)
    if not match:
        raise ValueError(f"Expected a stable version, got {tag!r}")
    return tuple(map(int, match.groups()))


def select(root):
    """Select stable releases only, without falling back if the newest fails verification."""
    result = {}
    for name in PRODUCTS:
        folder = root / name
        if not folder.is_dir():
            continue
        tags = [
            d.name for d in folder.iterdir() if d.is_dir() and STABLE.fullmatch(d.name)
        ]
        if tags:
            result[name] = max(tags, key=version)
    if not result:
        raise ValueError("No stable releases found")
    return result


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def entries(body):
    checksums = {}
    for line in body.splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  ([A-Za-z0-9][a-zA-Z0-9._-]+)", line)
        if not match or match[2] in checksums or match[2] in (BUNDLE, SUMS):
            raise ValueError("Expected one checksum per plain release filename")
        checksums[match[2]] = match[1]
    checked(bool(checksums), "No release checksums")
    return checksums


def read_index(repo, tag, index, chart_pin):
    product = PRODUCTS[repo]
    version(tag)
    release = tag[1:]
    revision = index["revision"]
    checked(re.fullmatch(r"[a-f0-9]{40}", revision), "Missing commit reference")
    checked(index["preview"] is False and index["version"] == release, "Wrong release")
    checked(index["chart"] == product["chart"], f"Chart name mismatch for {repo}")
    checked(
        type(index["workloads"]) is int and index["workloads"] > 0, "Missing workloads"
    )
    chart, _, digest = chart_pin.partition("@sha256:")
    checked(
        chart == REGISTRY + "charts/" + product["chart"] and SHA.fullmatch(digest),
        "Invalid chart pin",
    )
    checked(
        set(index["images"]) == set(product["images"]),
        f"Unexpected image set in {repo}",
    )
    images = {}
    for name, suffix in product["images"].items():
        row = index["images"][name]
        checked(
            row["target"] == name
            and row["repository"] == REGISTRY + suffix
            and row["revision"] == revision
            and row["version"] == release
            and row["preview"] is False
            and re.fullmatch(r"sha256:[a-f0-9]{64}", row["digest"]),
            f"Unexpected {repo} image for {name}",
        )
        images[name] = f"{row['repository']}@{row['digest']}"
    return {
        "tag": tag,
        "revision": revision,
        "release": f"{ORG}/{repo}/releases/tag/{tag}",
        "chart": chart_pin,
        "images": images,
    }


def verify(root, repo, tag, download=False):
    """Verify the publisher identity before processing any signed filenames."""
    checked(repo in PRODUCTS, "Unknown product")
    version(tag)
    path = root / repo / tag
    if download:
        path.mkdir(parents=True, exist_ok=True)

    def get(name):
        target = path / name
        if download:
            subprocess.run(
                [
                    "curl",
                    "--proto",
                    "=https",
                    "--proto-redir",
                    "=https",
                    "-fsSL",
                    "--max-time",
                    "120",
                    "--retry",
                    "3",
                    "--output",
                    str(target),
                    f"{ORG}/{repo}/releases/download/{tag}/{name}",
                ],
                check=True,
            )
        checked(
            target.is_file() and not target.is_symlink(), f"Missing {repo} file {name}"
        )
        return target

    sums, bundle = get(SUMS), get(BUNDLE)
    subprocess.run(
        [
            "cosign",
            "verify-blob",
            "--bundle",
            str(bundle),
            "--certificate-oidc-issuer",
            "https://token.actions.githubusercontent.com",
            "--certificate-identity",
            f"{ORG}/{repo}/.github/workflows/release.yml@refs/tags/{tag}",
            str(sums),
        ],
        check=True,
        timeout=120,
    )
    checksums = entries(sums.read_text())
    chart_name = PRODUCTS[repo]["chart"]
    required = {"chart-oci.txt", "images.json", f"{chart_name}-{tag[1:]}.tgz"}
    checked(required.issubset(checksums), f"Missing signed package data for {repo}")
    for name, expected in checksums.items():
        with get(name).open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        checked(actual == expected, f"Checksum mismatch on {repo}/{name}")
    result = read_index(
        repo,
        tag,
        json.loads((path / "images.json").read_bytes()),
        (path / "chart-oci.txt").read_text().strip(),
    )
    result["files"] = {
        key: "sha256:" + value for key, value in sorted(checksums.items())
    }
    result["manifest"] = "sha256:" + hashlib.sha256(sums.read_bytes()).hexdigest()
    return result


def reconcile(old, new):
    for name, previous in old.items():
        checked(name in new, f"Refusing to remove {name} from the directory")
        current = new[name]
        checked(
            version(previous["tag"]) <= version(current["tag"]),
            f"Older release of {name}",
        )
        if current["tag"] == previous["tag"]:
            checked(current == previous, f"Existing release changed for {name}")


def render(data):
    count = sum(len(item["images"]) for item in data.values())
    paragraphs = [
        '<p align="center"><img src="assets/marks/resana-core.png" alt="" width="64"></p>',
        "# Resana packages",
        f"**{len(data)} stable releases · {count} container images · {len(data)} Helm charts**",
        (
            "Choose the product you want to run. Each row links to the release, its signed file list "
            "and the exact container and chart references. The [machine-readable directory](releases.json) "
            "includes full SHA-256 digests and the commit behind every build."
        ),
        (
            "> [!NOTE]\n> [GitHub Packages](https://github.com/orgs/resana-ai/packages) may require "
            "sign-in and read access. You can verify the attached release files independently before "
            "requesting registry access. A package release alone does not indicate a live deployment."
        ),
        "## Published versions",
    ]
    rows = [
        "| Product | Version | Images | Chart | Source |",
        "| --- | --- | --- | --- | --- |",
    ]
    details = []
    for repo, p in PRODUCTS.items():
        if repo not in data:
            continue
        item = data[repo]
        tag, commit = item["tag"], item["revision"]
        files = f"{ORG}/{repo}/releases/download/{tag}"
        name = p["name"]
        size = len(item["images"])
        image_count = "1 image" if size == 1 else f"{size} images"
        icon = f'<img src="assets/marks/{p["chart"]}.png" width="24" alt="" align="absmiddle">'
        rows.append(
            f"| {icon} [{name}](#{p['chart']}) | [{tag}]({item['release']}) | "
            f"[{image_count}]({files}/images.json) | "
            f"[Helm archive]({files}/{p['chart']}-{tag[1:]}.tgz) | "
            f"[`{commit[:9]}`]({ORG}/{repo}/commit/{commit}) |"
        )
        refs = [
            "| Component | GHCR repository | Digest prefix |",
            "| --- | --- | --- |",
        ]
        for target, ref in [*item["images"].items(), ("Helm chart", item["chart"])]:
            registry, digest = ref.split("@sha256:")
            refs.append(f"| {target} | `{registry}` | `{digest[:16]}` |")
        details.extend(
            [
                f"### {name}",
                (
                    f"{p['area']} · [Release {tag}]({item['release']}) · [Images]({files}/images.json) · "
                    f"[Chart pin]({files}/chart-oci.txt) · [Checksums]({files}/{SUMS}) · "
                    f"[Signature]({files}/{BUNDLE})"
                ),
                "\n".join(refs),
            ]
        )
    example = next(repo for repo in PRODUCTS if repo in data)
    tag = data[example]["tag"]
    paragraphs.extend(
        [
            "\n".join(rows),
            "## Verify before deployment",
            (
                "For a single product, download its files into a fresh directory. This example uses the "
                "GitHub CLI, Cosign and GNU coreutils on Linux. Keep the tag and the expected signer together."
            ),
            (
                "```bash\nset -euo pipefail\n"
                f"repo=resana-ai/{example}\ntag={tag}\n"
                'work="$(mktemp -d)"\n'
                'gh release download "$tag" --repo "$repo" --dir "$work" --pattern "*"\n'
                'cd "$work"\n'
                "cosign verify-blob --bundle checksums.sigstore.json \\\n"
                "  --certificate-oidc-issuer https://token.actions.githubusercontent.com \\\n"
                '  --certificate-identity "https://github.com/$repo/.github/workflows/release.yml@refs/tags/$tag" \\\n'
                "  checksums.sha256\n"
                "sha256sum --check checksums.sha256\n"
                "cat chart-oci.txt images.json\n```"
            ),
            (
                "Compare the revision with the tagged commit. Follow the "
                "[release guide](https://github.com/resana-ai/resana-core/blob/main/docs/releases.md) "
                "to verify signatures in the registry and inspect the rendered workloads."
            ),
            (
                "> [!IMPORTANT]\n> Pull by the full digest from the verified files. The short prefixes below "
                "are for visual comparison only. If the signer, commit or checksum differs, stop and keep "
                "your current deployment."
            ),
            "## Package paths",
            (
                "Image repositories follow the product repository name. Helm uses the chart name. "
                "For example, Pazira uses `pazir` for its source repository and `pazira` for the chart."
            ),
            *details,
            "## Reproduce this directory",
            (
                "From this repository, run `python3 scripts/catalog.py --check` with Python 3.11 or "
                "newer, curl and Cosign. The command downloads the pinned public assets to a temporary directory, "
                "verifies their signatures and checksums, and compares the result with both committed files."
            ),
            (
                "Maintainers can supply an existing folder organized as `<repository>/<tag>/<asset>` "
                "with `python3 scripts/catalog.py --source /path/to/releases`. The builder selects the "
                "highest stable version for each repository. It rejects missing components, mixed revisions, "
                "older versions and changes to an existing version. Run `python3 -m unittest discover -s scripts` "
                "before committing the refreshed directory."
            ),
        ]
    )
    return "\n\n".join(paragraphs) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path, help="Directory containing product/tag/asset files"
    )
    parser.add_argument(
        "--check", action="store_true", help="Verify without changing files"
    )
    args = parser.parse_args()
    if args.source is None and not args.check:
        parser.error("Choose --check or provide --source to build the directory")
    old = json.loads(LOCK.read_bytes()) if LOCK.exists() else {}
    with tempfile.TemporaryDirectory() as directory:
        root = args.source if args.source else Path(directory)
        if args.source:
            tags = select(root)
        else:
            checked(old, "Missing releases.json")
            tags = {key: value["tag"] for key, value in old.items()}
        data = {}
        for repo, tag in tags.items():
            data[repo] = verify(root, repo, tag, download=args.source is None)
            print(repo, tag, len(data[repo]["images"]), "images and chart verified")
    reconcile(old, data)
    files = {
        LOCK: json.dumps(data, indent=2, sort_keys=True) + "\n",
        GUIDE: render(data),
    }
    for file, source in files.items():
        if args.check:
            checked(file.read_text() == source, f"Rebuild {file.name}")
        else:
            file.write_text(source)


if __name__ == "__main__":
    main()

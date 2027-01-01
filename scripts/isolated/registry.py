"""Collect product definitions on public main and exercise Core without a model."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from time import monotonic
from xml.etree import ElementTree

import guides
from journeys import database
from registry_exports import PRODUCTS

ROOT = Path("/work/registry")
RESULT = guides.OUT / "registry.json"
SLUG = {key: ("pazir" if key == "pazira" else key) for key in PRODUCTS}
CORE = ROOT / "resana-core"


def execute(folder, command, *, extra=None, limit=400):
    env = {key: os.environ[key] for key in (
        "HOME", "PATH", "TZ", "LANG", "UV_PYTHON_DOWNLOADS", "PYTHONDONTWRITEBYTECODE"
    )}
    job = subprocess.run(
        command, cwd=folder, env={**env, **(extra or {})}, timeout=limit,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
    )
    if job.returncode:
        # Return exception classes and line locations only. Keep inputs and HTTP bodies ephemeral.
        lines = re.findall(r"\b[\w_]+\.py[\":, ]+(?:line )?[0-9]+", job.stdout)
        errors = sorted(set(re.findall(r"\b\w+(?:Error|Exception)\b", job.stdout)))
        print(folder.name, Path(command[0]).name, lines[-10:], errors[:10], flush=True)
        raise RuntimeError("Stage failed")
    return job.stdout


def load(product):
    folder = ROOT / SLUG[product]
    target = ROOT / (product + ".json")
    execute(folder, ["uv", "sync", "--locked", "--no-dev", "--package", product + "-api"])
    search = ("apps/api/src", "packages/py-common/src", "scripts")
    execute(folder, [
        ".venv/bin/python", guides.JOB / "registry_exports.py", product, target,
    ], extra={"PYTHONPATH": os.pathsep.join(str(folder / path) for path in search)})
    return json.loads(target.read_bytes())


def inputs():
    if not (Path("/work/.resana-opensandbox").is_file() and __debug__) or any(
        os.environ.get(name) for name in ("OPENROUTER_API_KEY", "GITHUB_TOKEN", "GH_TOKEN")
    ):
        raise SystemExit("Requires an isolated verification job")
    pins = json.loads((guides.JOB / "revisions.json").read_bytes())
    if set(pins) != {*SLUG.values(), "resana-core"} or not all(
        re.fullmatch("[0-9a-f]{40}", sha) for sha in pins.values()
    ):
        raise ValueError("The registry requires ten products and Core")
    return pins


def assemble(pins, result, save):
    save("checkout")
    guides.ROOT.mkdir()
    ROOT.mkdir()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(guides.fetch, repo, sha, ROOT / repo) for repo, sha in pins.items()]
        for future in futures:
            future.result()
    inventory = {}
    for product in PRODUCTS:
        save("export-" + product)
        specs = load(product)
        if inventory.keys() & specs.keys():
            raise ValueError("Duplicate template ID")
        inventory.update(specs)
        print(product, len(specs), flush=True)
    result["per_product"] = dict(Counter(name.split("/")[1] for name in inventory))
    if len(inventory) != 61 or set(result["per_product"]) != set(PRODUCTS):
        raise ValueError("Review fixture and inventory changes")
    (ROOT / "inventory.json").write_text(json.dumps(inventory))
    save("core")
    execute(CORE, ["uv", "sync", "--locked"])
    return inventory


def main():
    pins = inputs()
    started = monotonic()
    result = dict(revisions=pins, passed=False, adapter_only=["niroo"])
    def save(phase):
        result.update(phase=phase, seconds=round(monotonic() - started, 2))
        RESULT.write_text(json.dumps(result, indent=2) + "\n")

    inventory = assemble(pins, result, save)
    suite = "tests/integration/test_product_registry_snapshot.py"
    shutil.copyfile(guides.JOB / "registry_test.py", CORE / suite)
    shutil.copyfile(guides.JOB / "registry_fixtures.py", CORE / "tests/integration/registry_fixtures.py")
    report = ROOT / "result.xml"
    save("registration")
    with database("resana-core") as urls:
        output = execute(CORE, [
            ".venv/bin/python", "-m", "pytest", "-q", "--tb=short", "--junitxml", report, suite,
        ], extra=urls)
    rows = ElementTree.parse(report).findall(".//testcase")
    if (len(rows) != 1 or any(list(row) for row in rows)
            or not re.search(r"(?m)^live model requests: 0\s*$", output)):
        raise ValueError("Registration must complete without a skipped test or model operation")
    readback = json.loads((ROOT / "read-back.json").read_bytes())
    if readback.keys() != inventory.keys():
        raise ValueError("Missing prompt receipt")
    result.update(
        passed=True, templates=readback, registered=len(readback),
        rendered=2 * len(readback), model_requests=0, finished=datetime.now(UTC).isoformat(),
    )
    save("complete")


if __name__ == "__main__":
    main()

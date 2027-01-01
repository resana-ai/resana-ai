"""Replay selected user workflows in a disposable sandbox, with aggregate receipts."""

from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess as sp
import tarfile
import tempfile
from time import monotonic, sleep
from xml.etree import ElementTree as ET

import guides
import theme

PG = Path("/usr/lib/postgresql/17/bin")
REPORT = guides.OUT / "journeys.json"


def invoke(repo, *args, env=None, check=True, timeout=600):
    result = sp.run(args, cwd=repo, env=env, stdout=sp.PIPE, stderr=sp.STDOUT,
                    timeout=timeout, text=True, errors="replace")
    if check and result.returncode:
        raise ValueError(f"{Path(args[0]).name} exited {result.returncode}")
    return result


@contextmanager
def loopback(base, port, *command):
    with sp.Popen(command, cwd=base, stdout=sp.DEVNULL, stderr=sp.DEVNULL) as server:
        try:
            for _ in range(100):
                if server.poll() is not None:
                    raise ValueError(f"Fixture on {port} exited before startup")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    sleep(0.05)
            else:
                raise ValueError(f"Fixture on {port} failed to start")
            yield
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except sp.TimeoutExpired:
                    server.kill()


@contextmanager
def database(product):
    """Create a PostgreSQL cluster per test run, including the pre-fix run."""
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        base = Path(temp)
        password = secrets.token_hex(24)
        key = base / "password"
        key.write_text(password + "\n")
        for path in (key, base):
            shutil.chown(path, user="postgres", group="postgres")

        def pg(tool, *args):
            invoke("/tmp", "runuser", "-u", "postgres", "--", PG / tool, *args)

        pg("initdb", "-D", base / "data", "--locale=C.UTF-8", "--auth-local=peer",
           "--auth-host=scram-sha-256", f"--pwfile={key}")
        key.unlink()
        ctl = ("-D", base / "data", "-w")
        pg("pg_ctl", *ctl, "-l", base / "log", "-o", f"-h 127.0.0.1 -p 25480 -k {base}", "start")
        try:
            db = "test_" + product.replace("-", "_") + "_workflows"
            pg("createdb", "-h", base, "-p", "25480", db)
            host = f"postgres:{password}@127.0.0.1:25480"
            urls = {
                "TEST_DISPOSABLE_POSTGRES": f"postgresql+asyncpg://{host}/{db}",
                product.upper() + "_TEST_PG_ADMIN": f"postgresql://{host}/postgres",
            }
            if product == "jaryan":
                urls["JARYAN_TEST_DATABASE_URL"] = urls["TEST_DISPOSABLE_POSTGRES"]
            if product in {"tajrobe", "masir"}:
                urls["TEST_DATABASE_URL"] = urls["TEST_DISPOSABLE_POSTGRES"]
            if product == "niroo":
                urls["NIROO_TEST_PG_ADMIN"] = f"postgresql+asyncpg://{host}/postgres"
            with ExitStack() as stack:
                if product in {"resana-core", "pazira"}:
                    stack.enter_context(loopback(
                        base, 25481, "valkey-server", "--bind", "127.0.0.1", "--port", "25481",
                        "--save", "", "--appendonly", "no", "--dir", str(base),
                    ))
                if product == "pazira":
                    urls["PAZIRA_TEST_VALKEY_PORT"] = "25481"
                if product == "resana-core":
                    stack.enter_context(loopback(
                        base, 25483, "/work/mailpit", "--listen", "127.0.0.1:25483",
                        "--smtp", "127.0.0.1:25482", "--disable-version-check", "--enable-chaos",
                    ))
                    urls.update(
                        CORE_TEST_POSTGRES=urls["TEST_DISPOSABLE_POSTGRES"],
                        CORE_TEST_REDIS="redis://127.0.0.1:25481/0",
                        CORE_TEST_SMTP_PORT="25482",
                        CORE_TEST_MAILPIT="http://127.0.0.1:25483",
                    )
                yield urls
        finally:
            pg("pg_ctl", *ctl, "-m", "fast", "stop")


def summary(code, total, passed, failed, skipped, errors):
    return dict(exit=code, total=total, passed=passed, skipped=skipped, failed=failed,
                errors=errors, ok=code == 0 and total == passed and passed > 0)


def api_suite(slug, src, tests, output):
    name = "pazira" if slug == "pazir" else slug
    report = output.with_suffix(".xml")
    # This suite visits all 17 product directories and their chapters in four
    # layouts. Keep the per-action timeouts in the browser unchanged.
    budget = 1800 if "tests/integration/test_guide_navigation.py" in tests else 600
    with database(name) as urls:
        result = invoke(src, ".venv/bin/python", "-m", "pytest", "-q", "--tb=short",
                        "--junitxml", report, *tests, env={**os.environ, **urls}, check=False, timeout=budget)
    if not report.is_file():
        raise ValueError(f"Missing pytest report, exit {result.returncode}")
    tree = ET.parse(report)
    cases = list(tree.iter("testcase"))
    failed, errors = [], []
    for case in cases:
        key = case.get("name", "").split("[")[0]
        name = key if re.fullmatch("test_[a-z0-9_]+", key) else "collection"
        for tag, rows in (("error", errors), ("failure", failed)):
            for node in case.findall(tag):
                body = (node.text or "") + "\n" + node.get("message", "")
                rows.append({
                    "test": name,
                    "lines": re.findall(r"([a-zA-Z_][a-zA-Z_0-9]*[.]py:[0-9]+)", body)[-4:],
                    "errors": sorted(set(re.findall(r"\b[A-Z][a-zA-Z]*(?:Exception|Error)\b", body)))[:4],
                    "assertion": "assert " in body or "AssertionError" in body,
                    "attributes": re.findall(r"has no attribute '([a-zA-Z_][a-zA-Z0-9_]*)'", body)[:2],
                })
    skipped = len(list(tree.iter("skipped")))
    return summary(result.returncode, len(cases),
                   len(cases) - len(failed) - len(errors) - skipped, failed, skipped, errors)


def web_suite(src, case, output):
    report = output.with_suffix(".json")
    web = src / case.get("web", "apps/web")
    tz = case.get("timezone", "UTC")
    if tz not in {"UTC", "America/New_York"}:
        raise ValueError("Unexpected timezone")
    result = invoke(web, "node_modules/.bin/vitest", "run",
                    *((src / t).relative_to(web) for t in case["tests"]),
                    "--maxWorkers=1", "--reporter=json", f"--outputFile={report}", env={**os.environ, "TZ": tz}, check=False)
    if not report.is_file():
        raise ValueError(f"Missing Vitest report, exit {result.returncode}")
    data = json.loads(report.read_bytes())
    failed, errors = [], []
    for file in data["testResults"]:
        if not file["assertionResults"]:
            errors.append(Path(file["name"]).name)
        for index, test in enumerate(file["assertionResults"], start=1):
            if test["status"] == "failed":
                body = " ".join(test["failureMessages"])
                failed.append({
                    "file": Path(file["name"]).name, "case": index,
                    "lines": re.findall(r"([a-zA-Z0-9_-]+[.]test[.]tsx?:[0-9]+)", body)[-3:],
                    "errors": sorted(set(re.findall(r"\b[A-Z][a-zA-Z]*Error\b", body)))[:4],
                    "undefined": re.findall(r"ReferenceError: ([A-Za-z0-9_]{1,35}) is not defined", body)[:2],
                })
    return summary(result.returncode, data["numTotalTests"], data["numPassedTests"],
                   failed, data["numPendingTests"] + data.get("numTodoTests", 0), errors)


def frontend_paths(paths):
    return [p for p in paths if p.endswith((".ts", ".tsx", ".json", ".css"))]


def quality(src, case):
    paths = case["tests"] + case["source"]
    if case["kind"] == "api":
        paths = [p for p in paths if p.endswith((".py", ".pyi"))]
        steps = [
            ("lint", src, [".venv/bin/ruff", "check", "--output-format=concise", *paths]),
            ("format", src, [".venv/bin/ruff", "format", "--check", *paths]),
        ]
    elif case.get("checkEngine"):
        if case["product"] != "niroo" or case["web"] != "packages/ui":
            raise ValueError("Unexpected package")
        web = src / case["web"]
        steps = [
            ("eslint", web, ["node_modules/.bin/eslint", "src"]),
            ("typecheck", web, ["node_modules/.bin/tsc", "--noEmit"]),
        ]
    else:
        web = src / case.get("web", "apps/web")
        steps = [
            ("eslint", web, ["node_modules/.bin/eslint", *(
                str((src / p).relative_to(web)) for p in paths if p.endswith((".ts", ".tsx"))
            )]),
            ("typegen", web, ["node_modules/.bin/next", "typegen"]),
            ("typecheck", web, ["node_modules/.bin/tsc", "--noEmit"]),
        ]

    if case.get("prettier"):
        steps.append(("format", src, ["node_modules/.bin/prettier", "--check", *frontend_paths(case.get("changed", paths))]))
    if case["kind"] == "api":
        if case.get("product") in {"niroo", "ahanroba"}:
            # pytest uses importlib mode for namespace packages under apps/api.
            steps.append(("mypy", src, [".venv/bin/mypy", *case["source"]]))
            steps.append(("mypy-tests", src, [
                ".venv/bin/mypy", "--explicit-package-bases", *case["tests"],
            ]))
        elif case.get("product") == "resana-core" and "tests/unit/test_proofreading.py" in paths:
            # Check production code and the new typed prompt tests. The original
            # short-correction route tests use untyped fixtures outside mypy's package.
            steps.append(("mypy", src, [".venv/bin/mypy", *case["source"], "tests/unit/test_proofreading.py"]))
        elif case.get("product") in {"masir", "vaght"}:
            # Use the repositories' complete strict source targets. Their older
            # fixture modules do not provide strict annotations.
            targets = {
                "vaght": ["apps/api/src", "apps/sync/src", "packages", "scripts"],
                "masir": ["masir-api/src", "masir-planner/src"],
            }
            steps.append(("mypy", src, [".venv/bin/mypy", *targets[case["product"]]]))
        elif case.get("product") == "tajrobe":
            # Match namespace imports from the api, worker and test roots below.
            steps.append(("mypy", src, [".venv/bin/mypy", "--explicit-package-bases", *paths]))
        elif case.get("product") == "resana-core" and case.get("browser"):
            # Core's Playwright tests import their peers as top-level modules.
            # Give mypy their import names too, avoiding a second integration.* copy.
            assert all(Path(path).parent == Path("tests/integration") for path in paths)
            modules = [part for path in paths for part in ("-m", Path(path).stem)]
            steps.append(("mypy", src, [".venv/bin/mypy", *modules]))
        else:
            steps.append(("mypy", src, [".venv/bin/mypy", *paths]))
    checks = {}
    for label, root, command in steps:
        env = None
        if label == "mypy" and case.get("product") == "resana-core":
            env = {**os.environ, "MYPYPATH": str(src / "tests/integration")}
        if label == "mypy" and case.get("product") == "tajrobe":
            # Mirror the monorepo source roots and pytest's imports from conftest.
            paths_for_check = ("apps/api/src", "apps/worker/src", "apps/api/tests")
            env = {**os.environ, "MYPYPATH": os.pathsep.join(str(src / p) for p in paths_for_check)}
        if label == "mypy" and case.get("product") == "jaryan":
            roots = ("services/jaryan-api", "tests/support", "libs/jaryan-common")
            env = {**os.environ, "MYPYPATH": os.pathsep.join(str(src / path) for path in roots)}
        if label == "mypy" and case.get("product") == "kadr":
            env = {**os.environ, "MYPYPATH": str(src / "apps/api/tests/integration")}
        result = invoke(root, *command, env=env, check=False)
        checks[label] = result.returncode == 0
        if result.returncode:
            # The command checks source only. Surface diagnostics without test data or variables.
            print(label, root.name)
            for line in result.stdout.splitlines()[:55]:
                if re.search(r"(error TS\d+|would reformat|:[0-9]+:[0-9]+: |error: |[eo]rror  )", line, re.I):
                    print(line[:215])
    if case.get("product") == "shafaf" and "apps/web/scripts/messages.py" in paths:
        # Run the authoring command on a copy. Formatting may be applied separately.
        with tempfile.TemporaryDirectory(dir=guides.ROOT) as tmp:
            clone = Path(tmp) / "web"
            shutil.copytree(src / "apps/web/scripts", clone / "scripts")
            invoke(clone, "python", "scripts/messages.py", env={
                **os.environ, "PYTHONPATH": str(src / "packages/py-common/src"),
            })
            checks["catalogs"] = all(
                json.loads((clone / file).read_bytes()) ==
                json.loads((src / "apps/web" / file).read_bytes())
                for file in ("src/i18n/messages/en.json", "src/i18n/messages/fa.json")
            )
        checks["messages"] = invoke(
            src / "apps/web", "python", "scripts/check_messages.py", check=False,
        ).returncode == 0
    return checks


INBOX_CONTRACTS = (
    "contracts/openapi/ahanroba-api.json", "apps/web/src/lib/api/schema.d.ts",
    "docs/agent-actions.md",
)


def inbox_contracts(src, case, row, pnpm):
    if case["product"] != "ahanroba" or case["kind"] != "api" or case["generate"] != "inbox":
        raise ValueError("Unexpected source for inbox contracts")
    row["step"] = "contracts"
    for name in (*INBOX_CONTRACTS, "deploy/resana/product.yaml"):
        path = src / name
        if path.resolve() != path or not path.is_file():
            raise ValueError("Missing published reference file")
    manifest = src / "deploy/resana/product.yaml"
    original = guides.digest(manifest)
    prior = {p: guides.digest(src / p) for p in INBOX_CONTRACTS}
    invoke(src, ".venv/bin/python", "-m", "ahanroba_api", "openapi", INBOX_CONTRACTS[0])
    invoke(src, ".venv/bin/python", "scripts/agent_actions.py")
    if guides.digest(manifest) != original:
        raise ValueError("Unexpected change to assistant tools")
    row["step"] = "contract-types"
    manager = json.loads((src / "package.json").read_bytes())["packageManager"]
    version = manager.removeprefix("pnpm@")
    if version not in pnpm:
        pnpm[version] = theme.npm("pnpm", version) / theme.PNPM[version]
    invoke(src, "node", pnpm[version], "--filter", "web...", "install",
           "--ignore-scripts", "--frozen-lockfile", "--prefer-offline")
    invoke(src, "node", pnpm[version], "--filter", "web", "api:types")
    hashes = {p: guides.digest(src / p) for p in INBOX_CONTRACTS}
    row["contracts"] = hashes
    row["generated"] = {p: v for p, v in prior.items() if hashes[p] != v}
    if row["generated"] and case["base"] == case["revision"]:
        raise ValueError("Published contracts do not reproduce")


def exercise(product, case, directory, row, pnpm):
    started = monotonic()
    if case.get("timezone"):
        row["timezone"] = case["timezone"]
    src = directory / "candidate"
    guides.fetch(product, case["revision"], src)
    landing = "tests/integration/test_team_landing.py"
    if landing in case["tests"]:
        if product != "resana-core" or case["base"] != case["revision"]:
            raise ValueError("Unexpected navigation target")
        with (src / landing).open("xb") as output:
            output.write((guides.JOB / "team_landing.py").read_bytes())
    paths = case["source"] + case["tests"]
    for name in paths:
        path = src / name
        if path.resolve() != path or not path.is_file() or ".." in Path(name).parts:
            raise ValueError(f"Unexpected journey file {name}")
    submitted = {name: guides.digest(src / name) for name in paths}
    api = case["kind"] == "api"
    row.update(step="dependencies")
    if api:
        flags = [] if product == "resana-core" else ["--all-packages"]
        if product == "masir":
            flags.extend(["--all-groups", "--all-extras"])
        invoke(src, "uv", "sync", "--locked", *flags)
        if product in {"masir", "jooya", "fori"} and case.get("changed"):
            # Format the selected files with the locked Python toolchain, including
            # pre-existing companion tests. A main replay always uses untouched files.
            row["step"] = "ruff"
            invoke(src, ".venv/bin/ruff", "format", *(p for p in paths if p.endswith(".py")))
        if product == "jaryan":
            # Jaryan tests read service manifests and validate JSON event payloads.
            # Install type declarations only, keeping locked runtime versions.
            declarations = directory / "type-requirements.txt"
            declarations.write_text(
                "types-jsonschema==4.26.0.20261006 "
                "--hash=sha256:29301f4e65e3928540cdf5e23ad716e38bb0c0b416a48dada213edd3d70206ec\n"
                "types-PyYAML==6.0.12.20261206 "
                "--hash=sha256:ff9edf01ca2e513a10bfee745e6be045dc4e835491ecb4b2c55b583bfc6675a6\n"
            )
            invoke(src, "uv", "pip", "install", "--python", ".venv/bin/python",
                   "--no-deps", "--only-binary", ":all:", "--require-hashes", "-r", declarations)
        if case.get("browser"):
            # Some suites use Playwright's bundled shell and others the system binary.
            row["step"] = "browser"
            invoke(src, ".venv/bin/playwright", "install", "--only-shell", "chromium")
    else:
        package = json.loads((src / case.get("web", "apps/web") / "package.json").read_bytes())
        manager = json.loads((src / "package.json").read_bytes()).get("packageManager", "pnpm@12.14.0")
        version = manager.removeprefix("pnpm@")
        if version not in pnpm:
            pnpm[version] = theme.npm("pnpm", version) / theme.PNPM[version]
        filters = ["--filter", "web..." if case.get("checkEngine") else package["name"] + "..."]
        if case.get("prettier"):
            filters.extend(["--filter", "."])
        invoke(src, "node", pnpm[version], *filters, "install", "--ignore-scripts",
               "--frozen-lockfile", "--prefer-offline")
        if case.get("prettier") and case.get("changed"):
            row["step"] = "prettier"
            invoke(src, "node_modules/.bin/prettier", "--write", *frontend_paths(case["changed"]))

    rebuilt = set()
    if case.get("bundleScenes"):
        bundles = {"src/resana_core/web/static/iso.js", "src/resana_core/web/static/reference/art.js"}
        if product != "resana-core" or not case.get("browser") or set(case["source"]) != (
            bundles | {"scripts/iso/engine.ts"}
        ):
            raise ValueError("Unexpected scene input")
        row["step"] = "render-bundles"
        binary = theme.npm("@esbuild/linux-x64", "0.28.0") / "esbuild"
        binary.chmod(0o755)
        if invoke(src, binary, "--version").stdout.strip() != "0.28.0":
            raise ValueError("Unrecognized esbuild version")
        invoke(src, "sh", "scripts/iso/build.sh", env={**os.environ, "ESBUILD": str(binary)})
        rebuilt = {name for name in bundles if guides.digest(src / name) != submitted[name]}
        if case["revision"] == case["base"] and rebuilt:
            raise ValueError("Public scene bundles do not reproduce")
        if case["revision"] != case["base"]:
            if rebuilt != bundles:
                raise ValueError("The shared engine must rebuild both scene bundles")
            case = {**case, "changed": sorted(set(case["changed"]) | rebuilt)}
        row["scene_bundles"] = sorted(bundles)
    hashes = row["sources"] = {name: guides.digest(src / name) for name in paths}
    row["formatted"] = {k: v for k, v in submitted.items() if v != hashes[k]}
    allowed = set(case["changed"]) if case.get("prettier") and case.get("changed") else set()
    if api and product in {"masir", "jooya", "fori"} and case.get("changed"):
        allowed = {p for p in paths if p.endswith(".py")}
    if not row["formatted"].keys() <= allowed | rebuilt:
        raise ValueError("Unexpected changes before running tests")

    # A component introduced by the patch has no before-state. Keep its
    # checks mandatory and report them apart from comparable regressions.
    added = set(case.get("newComponentTests", []))
    paired = [name for name in case["tests"] if name not in added]
    if not paired or added - set(case["tests"]) or (added and api):
        raise ValueError("Expected paired checks and optional new UI coverage")

    selected = case.get("select", {})
    if not selected.keys() <= set(case["tests"]) or not all(
        re.fullmatch("test_[a-z0-9_]+", t) for t in selected.values()
    ):
        raise ValueError("Unknown test target")
    targets = [p + "::" + selected[p] if p in selected else p for p in case["tests"]]

    def test(key):
        row.update(step=key)
        path = directory / key
        row[key] = (api_suite(product, src, targets, path)
                    if api else web_suite(src, {**case, "tests": paired}, path))
        print(product, key, json.dumps(row[key])[:1600])

    if case["base"] != case["revision"]:
        base = directory / "baseline"
        guides.fetch(product, case["base"], base)
        originals = {}
        for name in case["source"]:
            if name in case["changed"]:
                path = src / name
                originals[path] = path.read_bytes()
                if (base / name).is_file():
                    shutil.copyfile(base / name, path)
                else:
                    path.unlink()
        try:
            test("before")
        finally:
            for path, data in originals.items():
                path.write_bytes(data)
        shutil.rmtree(base)
    test("after")
    if added:
        row["newComponents"] = web_suite(
            src, {**case, "tests": sorted(added)}, directory / "new-components",
        )
    row["step"] = "quality"
    row["checks"] = quality(src, case)
    if case.get("checkEngine") or case.get("styleVendor"):
        if product != "niroo":
            raise ValueError("Unexpected UI distribution")
        row["step"] = "consumers"
        full = web_suite(src, {**case, "web": "packages/ui", "tests": []}, directory / "all-widgets")
        consumers = ["apps/web/tests/unit/" + name + ".test.tsx"
                     for name in ("landing-scene", "landing-startup", "guide-art")]
        app = web_suite(src, {"tests": consumers}, directory / "web-consumers")
        row.update(widgets=full, consumers=app)
        row["checks"].update(widgets=full["ok"], consumers=app["ok"])
        row["step"] = "vendor"
        vendor = "packages/ui/VENDOR.json"
        script = "packages/ui/scripts/vendor-hash.mjs"
        previous = guides.digest(src / vendor)
        if case.get("changed"):
            invoke(src, "node", script)
        invoke(src, "node", script, "--check")
        row["contracts"] = {vendor: guides.digest(src / vendor)}
        if previous != row["contracts"][vendor]:
            row["generated"] = {vendor: previous}
    if case.get("generate"):
        inbox_contracts(src, case, row, pnpm)
    if case.get("toolsCore"):
        from generate_tools import generate_tools
        generate_tools(product, src, case, row)
    if any(guides.digest(src / name) != digest for name, digest in hashes.items()):
        raise ValueError("The test run changed submitted files")
    before = row.get("before")
    reproduced = before is None or (
        before["exit"] == 1 and bool(before["failed"]) and not before["errors"]
        and not before["skipped"] and before["total"] == row["after"]["total"]
    )
    row.update(
        step="evaluated", seconds=round(monotonic() - started, 2),
        passed=(reproduced and row["after"]["ok"] and all(row["checks"].values())
                and (not added or row["newComponents"]["ok"])),
    )


def main():
    cases = json.loads((guides.JOB / "journeys.json").read_bytes())
    guides.ROOT.mkdir(exist_ok=True)
    pnpm = {}
    if any(case["kind"] == "web" or case.get("generate") for case in cases.values()):
        os.environ["PATH"] = str(theme.npm("node-linux-x64", theme.NODE)) + ":" + os.environ["PATH"]
    results = {}
    for key, case in cases.items():
        product = case.get("product", key)
        row = results[key] = dict(product=product, step="checkout", passed=False, base=case["base"],
                                      revision=case["revision"], kind=case["kind"])
        try:
            with tempfile.TemporaryDirectory(dir=guides.ROOT) as folder:
                exercise(product, case, Path(folder), row, pnpm)
                export = [*row["formatted"], *row.get("generated", {})]
                if row["passed"] and export:
                    with tarfile.open(guides.OUT / "formatted.tar", "a") as bundle:
                        for name in export:
                            path = Path(folder) / "candidate" / name
                            if path.resolve() != path or not path.is_file():
                                raise ValueError("Unexpected formatted path")
                            bundle.add(path, arcname=f"{key}/{name}", recursive=False)
        except (ValueError, KeyError, OSError, sp.SubprocessError, ET.ParseError) as exc:
            row["passed"] = False
            row["error"] = str(exc)[:180] if isinstance(exc, ValueError) else type(exc).__name__
        print(product, row.get("error"), row.get("checks"), row["passed"])
        REPORT.write_text(json.dumps(results, indent=2) + "\n")
    if not results or not all(row["passed"] for row in results.values()):
        raise SystemExit("One or more workflow checks are incomplete")


if __name__ == "__main__":
    main()

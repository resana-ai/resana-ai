"""Exercise public @resana/ui packages and reproduce review and menu focus bugs."""

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
from pathlib import Path
from time import monotonic

import guides
import refine

JOB = Path("/work/job")
OUT = Path("/work/output")
WORK = Path.home()
THEME = Path("src/theme.tsx")
FOCUS = Path("src/__tests__/theme-focus.test.tsx")
VENDOR = Path("VENDOR.json")
ART = Path("src/__tests__/illustrations.test.ts")
ART_REFERENCE = "fba74525a3dfc3f3c00862b9057edccc15e46ff1"
RENDERER = {
    "src/iso/devices.ts": "8d9c90d963168b2f1b6b87a21dc26ac565f43c69",
    "src/iso/engine.ts": "1a4bb76d4c328a21334a09832f94d20f2b48b93f",
    "src/topics.ts": "582e68fbc0421ace39de4fb1d8abfade03db8863",
}
UI = Path("packages/ui")
EXCLUDED = {"kadr", "niroo", "ahanroba"}
PUBLISHED = {"pazir", "fori", "moaref", "shafaf", "sohbat", "tik", "tavan", "vaght"}
TALENT = {"masir", "jaryan", "jooya", "vitrin", "separ", "tajrobe"}
ORIGINAL = "ce6f6fdc1ce8fbd5c1cb78dba4cbf071a4ce1da9"
REFERENCE = "91da367e8646f7f93061cc1a6fe5660b7767efdf"
LEGACY_TREES = {
    "masir": "85d511f27801214f9ce7e18f1b3de73fcb8867dcc85887c596feeeca173396a0",
    "jooya": "5d775fd787101cac4400855d0afff9c61b9f126c7837142d660f001080088e98",
}
COMMON_TREE = "1641f9a0c47194dd08f97c186b0e3fa8edd95aba1ed4a6129fcc51943280d8a1"
NODE = "24.14.0"
PNPM = {"12.10.1": "pnpm.mjs", "10.28.0": "pnpm.cjs", "12.14.0": "pnpm.mjs"}
DISCLOSURE = "keeps focus on the disclosure opened while the theme menu is closing"
KEYBOARD = "returns focus to the trigger on Escape and on keyboard selection"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def npm(name, version):
    """Fetch pinned Node and pnpm binaries without running package install hooks."""
    registry = "https://registry.npmjs.org/" + name
    curl = ["curl", "--disable", "-fsS", "--retry", "3", "--max-time", "90"]
    dist = json.loads(subprocess.check_output([*curl, f"{registry}/{version}"]))["dist"]
    url = f"{registry}/-/{name.split('/')[-1]}-{version}.tgz"
    require(dist["tarball"] == url, "Unexpected registry archive")
    data = subprocess.check_output([*curl, url])
    sri = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
    require(sri == dist["integrity"], "Registry integrity mismatch")
    root = WORK / f"{name}-{version}"
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as package:
        package.extractall(root, filter="data")
    return root / "package/bin"


def run(ui, *argv, accept=(0,)):
    result = subprocess.run(
        argv, cwd=ui, capture_output=True, text=True, errors="replace", timeout=210
    )
    if result.returncode not in accept:
        print((result.stdout + result.stderr)[-2000:])
        raise ValueError(f"{Path(argv[0]).name} exited {result.returncode}")
    return result


def blob(ui, path):
    return run(ui, "git", "hash-object", "--no-filters", path).stdout.strip()


def handoff(text):
    start = text.index("      <DropdownMenuContent")
    end = text.index("\n        <DropdownMenuRadioGroup", start)
    block = text[start:end]
    require("onCloseAutoFocus=" in block, "Missing menu handoff")
    return block


def vendor(ui, *, update=False):
    if update:
        run(ui, "node", "scripts/vendor-hash.mjs")
    run(ui, "node", "scripts/vendor-hash.mjs", "--check")
    data = json.loads((ui / VENDOR).read_bytes())
    require(data["package"] == "@resana/ui", "Unexpected UI package")
    return data


def vitest(ui, phase):
    full = phase in {"baseline", "full"}
    report = ui.parent.parent / f"{phase}.json"
    options = ["--coverage.enabled", "--coverage.reporter=json-summary"] if full else [FOCUS]
    proc = run(
        ui, "node_modules/.bin/vitest", "run", *options, "--maxWorkers=1",
        "--reporter=json", f"--outputFile={report}", accept=(0, 1),
    )
    if not report.is_file():
        print((proc.stdout + proc.stderr)[-1500:])
        raise ValueError(f"Missing {phase} test report")
    data = json.loads(report.read_bytes())
    cases = [test for file in data["testResults"] for test in file["assertionResults"]]
    failures = [test for test in cases if test["status"] == "failed"]
    if phase == "red":
        require(
            proc.returncode == 1 and len(cases) == 2 and len(failures) == 1
            and failures[0]["title"] == DISCLOSURE
            and any(t["title"] == KEYBOARD and t["status"] == "passed" for t in cases),
            "Expected only the original disclosure to fail",
        )
        message = " ".join(failures[0]["failureMessages"])
        require(all(s in message for s in ("toHaveFocus", "button", "summary")), "Wrong failure")
        return {"reproduced": DISCLOSURE, "passed": KEYBOARD}

    passed = data["numPassedTests"]
    ok = proc.returncode == 0 and passed > 0 and passed == data["numTotalTests"] == len(cases)
    result = {"ok": ok, "passed": passed, "total": data["numTotalTests"], "exit": proc.returncode}
    if not ok:
        result["failures"] = [case["title"] for case in failures][:10]
        print((proc.stdout + proc.stderr)[-1500:])
    if full:
        summary = ui / "coverage/coverage-summary.json"
        if summary.is_file():
            totals = json.loads(summary.read_bytes())["total"]
            result["coverage"] = {
                metric: totals[metric]["pct"]
                for metric in ("statements", "branches", "functions", "lines")
            }
        else:
            result["ok"] = False
    elif not {DISCLOSURE, KEYBOARD} <= {case["title"] for case in cases}:
        raise ValueError("Missing focus regressions")
    return result


# The 3.5 copies also initialized React state in an effect. Preserve their prop fallback,
# saved client preference and explicit selection independently of the other variants.
PREFERENCE = """  const saved = useSyncExternalStore(
    () => () => {},
    () => document.cookie.split("; ").find((pair) => pair.startsWith(THEME_COOKIE + "="))?.split("=")[1],
    () => undefined,
  );
  const [choice, setPref] = useState<ThemePreference>();
  const pref = choice ?? (saved === "light" || saved === "dark" || saved === "system" ? saved : initial);

"""

EXTRA_TESTS = """
afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = "resana_theme=; path=/; max-age=0";
  delete document.documentElement.dataset.theme;
});

it.each([
  ["light", "dark", "Light"],
  ["dark", "light", "Dark"],
  ["system", "light", "System"],
  ["unknown", "light", "Light"],
  ["", "dark", "Dark"],
] as const)("reads preference %s over initial %s", async (cookie, initial, expected) => {
  if (cookie) document.cookie = "resana_theme=" + cookie + "; path=/";
  render(<UIProvider locale="en"><ThemeToggle initial={initial} /></UIProvider>);
  await userEvent.click(screen.getByRole("button", {name: "Theme"}));
  expect(await screen.findByRole("menuitemradio", {name: expected})).toHaveAttribute("aria-checked", "true");
});

it("retains a keyboard selection across a parent rerender", async () => {
  const user = userEvent.setup();
  const form = (initial: "light" | "dark") => (
    <UIProvider locale="en"><ThemeToggle initial={initial} /></UIProvider>
  );
  const view = render(form("light"));
  const toggle = screen.getByRole("button", {name: "Theme"});
  toggle.focus();
  await user.keyboard("{Enter}");
  await waitFor(() => expect(screen.getByRole("menuitemradio", {name: "Light"})).toHaveFocus());
  await user.keyboard("{ArrowDown}");
  await waitFor(() => expect(screen.getByRole("menuitemradio", {name: "Dark"})).toHaveFocus());
  await user.keyboard("{Enter}");
  await waitFor(() => expect(toggle).toHaveFocus());
  expect(document.cookie).toContain("resana_theme=dark");
  expect(document.documentElement.dataset.theme).toBe("dark");
  document.cookie = "resana_theme=system; path=/";
  view.rerender(form("light"));
  await user.keyboard("{Enter}");
  expect(await screen.findByRole("menuitemradio", {name: "Dark"})).toHaveAttribute("aria-checked", "true");
  await user.keyboard("{Escape}");
  await waitFor(() => expect(toggle).toHaveFocus());
});

it("hydrates from the server choice and follows the saved system setting", async () => {
  const media = Object.assign(new EventTarget(), {matches: true});
  vi.stubGlobal("matchMedia", () => media);
  const menu = <UIProvider locale="en"><ThemeToggle initial="dark" /></UIProvider>;
  document.cookie = "resana_theme=system; path=/";
  const host = document.createElement("div");
  host.innerHTML = renderToString(menu);
  expect(host.querySelector(".lucide-moon")).toBeTruthy();
  const mismatch = vi.fn();
  let root: ReturnType<typeof hydrateRoot> | undefined;
  try {
    await act(async () => {
      root = hydrateRoot(host, menu, {onRecoverableError: mismatch});
    });
    expect(mismatch).not.toHaveBeenCalled();
    expect(host.querySelector(".lucide-monitor")).toBeTruthy();
    media.dispatchEvent(new Event("change"));
    expect(document.documentElement.dataset.theme).toBe("dark");
    media.matches = false;
    media.dispatchEvent(new Event("change"));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(document.cookie).toContain("resana_theme=system");
  } finally {
    await act(async () => { root?.unmount(); });
  }
});
"""


def candidate(ui, handler, test):
    source = (ui / THEME).read_text()
    start = source.index("  const [pref, setPref]")
    end = source.index('  useEffect(() => {\n    if (pref !== "system")', start)
    changed = (source[:start] + PREFERENCE + source[end:]).replace(
        "useEffect, useState }", "useEffect, useState, useSyncExternalStore }"
    ).replace("      <DropdownMenuContent>", handler)
    (ui / THEME).write_text(changed)
    imports = (
        'import { hydrateRoot } from "react-dom/client";\n'
        'import { renderToString } from "react-dom/server";\n'
        'import { afterEach, expect, it, vi } from "vitest";'
    )
    (ui / FOCUS).write_text(
        test.replace('import { expect, it } from "vitest";', imports) + EXTRA_TESTS
    )
    run(ui, "node_modules/.bin/prettier", "--write", THEME, FOCUS)
    require(
        changed.split() != source.split()
        and "".join((ui / THEME).read_text().split()) == "".join(changed.split()),
        "Unexpected changes outside formatting",
    )


def check(repo, checkout, row, managers, ref):
    ui = checkout / UI
    pkg = json.loads((checkout / "package.json").read_bytes())
    version = pkg.get("packageManager", "pnpm@12.14.0").removeprefix("pnpm@")
    pnpm = managers[version]
    row.update(pnpm=version)
    if repo in EXCLUDED:
        require(not any((ui / p).exists() for p in (THEME, FOCUS)), "Reassess theme scope")
        row.update(theme="not_applicable")
        selector = "web..." if repo == "ahanroba" else "@resana/ui"
        previous = vendor(ui) if (ui / VENDOR).exists() else None
        run(ui, "node", pnpm, "--filter", selector, "install", "--frozen-lockfile",
            "--ignore-scripts", "--prefer-offline")
        files = refine.check(repo, checkout, row, run, blob)
        if previous:
            updated = vendor(ui, update=bool(files))
            require({**previous, "sha256": updated["sha256"]} == updated, "Unexpected vendor change")
            row.update(vendor_before=previous["sha256"], vendor_after=updated["sha256"])
            if files:
                files.append(UI / VENDOR)
        run(ui, "node", pnpm, "run", "typecheck")
        row.update(mode="candidate" if files else "published", status="passed",
                   quality=["review-focus", "package-typecheck"])
        return files

    previous = vendor(ui)
    row["vendor_before"] = previous["sha256"]
    patch = not (ui / FOCUS).exists()
    if patch:
        require(
            repo in TALENT and previous["version"] == "3.5.0"
            and previous["sha256"] == LEGACY_TREES.get(repo, COMMON_TREE)
            and blob(ui, THEME) == ORIGINAL,
            "No approved patch for this package",
        )
    if repo == "pazir":
        require(blob(ui, FOCUS) == REFERENCE, "Recheck the reference test")
        ref.update(handler=handoff((ui / THEME).read_text()), test=(ui / FOCUS).read_text())

    if repo == "jooya":
        require(blob(ui, ART) == ART_REFERENCE, "Check reference illustrations")
        ref["art"] = (ui / ART).read_bytes()

    run(
        ui, "node", pnpm, "--filter", "@resana/ui", "install",
        "--frozen-lockfile", "--ignore-scripts", "--prefer-offline",
    )
    require(vendor(ui) == previous, "Install changed the vendor tree")
    if patch:
        row["baseline"] = vitest(ui, "baseline")
        print(repo, "baseline", row["baseline"])
        require(vendor(ui) == previous, "Baseline changed the vendor tree")
        (ui / FOCUS).write_text(ref["test"])
        row["original_focus"] = vitest(ui, "red")
        candidate(ui, ref["handler"], ref["test"])
    files = refine.check(repo, checkout, row, run, blob)
    if patch:
        files.extend([UI / THEME, UI / FOCUS])
    extra = 0
    if repo in TALENT and not (ui / ART).exists():
        require(patch and all(blob(ui, p) == h for p, h in RENDERER.items()), "Recheck renderer")
        (ui / ART).write_bytes(ref["art"])
        require(blob(ui, ART) == ART_REFERENCE, "Wrong illustration tests")
        files.append(UI / ART)
        extra = row["illustration_cases_added"] = 32
    row.update(mode="candidate" if files else "published", theme="candidate" if patch else "published")
    if files:
        files.append(UI / VENDOR)
        updated = vendor(ui, update=True)
        require(
            previous != updated and {**previous, "sha256": updated["sha256"]} == updated,
            "Only the vendor digest may change",
        )
    else:
        updated = previous

    handler = handoff((ui / THEME).read_text())
    require("".join(handler.split()) == "".join(ref["handler"].split()), "Review menu variant")
    row["focus"] = vitest(ui, "focus")
    require(row["focus"]["ok"], "Focus suite failed")
    if patch:
        require(row["focus"]["passed"] == 9, "Missing preference tests")
    run(ui, "node_modules/.bin/eslint", THEME, FOCUS, *([ART] if extra else []))
    run(ui, "node_modules/.bin/prettier", "--check", *([THEME, FOCUS] if patch else [FOCUS]))
    run(ui, "node", pnpm, "run", "typecheck")
    row["quality"] = ["scoped-eslint", "prettier", "package-typecheck"]
    row["full"] = vitest(ui, "full")
    require(row["full"]["ok"], "Full UI tests or coverage failed")
    if patch:
        require(
            row["full"]["passed"] == row["baseline"]["total"] + row["focus"]["passed"] + extra,
            "Full suite count changed beyond the new tests",
        )
    require(vendor(ui) == updated, "Checks changed the vendor tree")
    row.update(status="passed", vendor_after=updated["sha256"])
    return files


def main():
    products = set(json.loads((JOB / "products.json").read_bytes()))
    pins = json.loads((JOB / "revisions.json").read_bytes())
    expected = PUBLISHED | TALENT | EXCLUDED
    require(products == expected | {"resana-core"}, "Review the product registry")
    require(set(pins) == products, "Expected the full runner snapshot")
    require(all(re.fullmatch("[0-9a-f]{40}", s) for s in pins.values()), "Use full commit IDs")

    guides.ROOT.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    os.environ["PATH"] = str(npm("node-linux-x64", NODE)) + ":" + os.environ["PATH"]
    managers = {version: npm("pnpm", version) / file for version, file in PNPM.items()}
    require(run(WORK, "node", "-v").stdout.strip() == "v" + NODE, "Unexpected Node version")

    rows = {}
    ref = {}
    archive = OUT / "theme.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        for repo in ["pazir", "jooya", *sorted(TALENT - {"jooya"}), *sorted(PUBLISHED - {"pazir"}), *sorted(EXCLUDED)]:
            start = monotonic()
            row = rows[repo] = {"revision": pins[repo]}
            try:
                with tempfile.TemporaryDirectory(dir=WORK) as tmp:
                    checkout = Path(tmp) / repo
                    guides.fetch(repo, pins[repo], checkout)
                    files = check(repo, checkout, row, managers, ref)
                    row["files"] = [str(f) for f in files]
                    if row.get("mode") == "candidate":
                        for path in files:
                            file = checkout / path
                            require(file.is_file() and not file.is_symlink(), "Invalid output")
                            bundle.add(file, arcname=file.relative_to(tmp), recursive=False)
            except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
                row.update(status="failed", reason=str(exc).replace(str(WORK), ".")[:300])
            row["seconds"] = round(monotonic() - start, 1)
            print(repo, json.dumps(row))

    result = {
        "node": NODE,
        "scope": "Public vendored UI packages, jsdom only. Candidates require separate review.",
        "products": rows,
        "sha256": guides.digest(archive),
    }
    (OUT / "theme.json").write_text(json.dumps(result, indent=2) + "\n")
    if any(row["status"] == "failed" for row in rows.values()):
        raise SystemExit("Some UI packages failed verification")


if __name__ == "__main__":
    main()

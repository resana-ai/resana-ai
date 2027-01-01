"""Reproduce missed focus on the first AI review commit, then verify the correction."""

import json
from pathlib import Path

SOURCE = Path("packages/ui/src/refine.tsx")
TEST = Path("src/__tests__/refine-focus.test.tsx")
WEB_TEST = Path("src/components/refine-focus.test.tsx")
BEFORE = {
    "kadr": "7212815940fdb11bbfb8a0ebed7fec57de9c064f",
    "ahanroba": "8a0a02714d722b5bdf6e676815172f24a5497d53",
}
SHARED = "6e2b347d6d72067d1b6e14c3f7dd93730dbaa66a"
TITLE = "preserves review, acceptance and undo focus in "
EXPECTED = {TITLE + lang for lang in ("en", "fa")}
ASSERTION = "expect(reviewFocus[0]).toBe(true);"


def replace(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"Recheck source edit around {old[:40]}")
    return source.replace(old, new)


def observe(source):
    """A child layout effect runs before its parent Profiler, a passive effect after."""
    source = 'import { Profiler } from "react";\n' + source
    source = replace(
        source, '  vi.stubGlobal("fetch", fetcher);',
        """  vi.stubGlobal("fetch", fetcher);
  // Record the first commit, before passive effects can hide a lost handoff.
  const reviewFocus: boolean[] = [];
  function observeReview() {
    const review = document.querySelector("[data-refine-review]");
    if (review) reviewFocus.push(document.activeElement === review);
  }""",
    )
    child = '<RefineFor target="about" product="masir" surface="week.reflection" locale={locale} />'
    source = replace(
        source, child, '<Profiler id="review" onRender={observeReview}>\n        '
        + child + "\n      </Profiler>",
    )
    source = replace(
        source, 'return { field, opener, panel: screen.getByRole("region"), signal, reply };',
        'return { field, opener, panel: screen.getByRole("region"), signal, reply, reviewFocus };',
    )
    # Scope the assertion to the existing successful EN and FA review cases.
    previous, tail = source.split(TITLE)
    body, later = tail.split("\nit.", maxsplit=1)
    body = replace(body, "{ field, reply }", "{ field, reply, reviewFocus }")
    use = 'const use = await screen.findByRole("button", { name: text.use });'
    pad = body.split(use)[0].splitlines()[-1]
    body = replace(body, use, use + "\n" + pad + ASSERTION)
    return previous + TITLE + body + "\nit." + later


def run_case(run, root, test, phase):
    output = root.parent.parent / ("review-" + phase + ".json")
    cmd = ["node_modules/.bin/vitest", "run", test, "--maxWorkers=1",
           "--reporter=json", f"--outputFile={output}"]
    if phase == "before":
        cmd.extend(["-t", TITLE.strip()])
    proc = run(root, *cmd, accept=(0, 1))
    if not output.is_file():
        print((proc.stdout + proc.stderr)[-1000:])
        raise ValueError("Missing review test report")
    data = json.loads(output.read_bytes())
    cases = [case for file in data["testResults"] for case in file["assertionResults"]]
    selected = {t["title"] for t in cases if t["title"] in EXPECTED}
    failed = [t for t in cases if t["status"] == "failed"]
    if selected != EXPECTED:
        raise ValueError("Missing review locale")
    if phase == "before":
        if proc.returncode != 1 or {t["title"] for t in failed} != EXPECTED or not all(
            "expected false to be true" in " ".join(t["failureMessages"]) for t in failed
        ):
            print((proc.stdout + proc.stderr)[-1000:])
            raise ValueError("Both locales must miss focus on the original commit")
        return sorted(selected)
    if proc.returncode or len(cases) != data["numPassedTests"] or failed:
        print((proc.stdout + proc.stderr)[-1000:])
        raise ValueError("Review tests did not all pass")
    return len(cases)


def check(repo, checkout, row, run, blob):
    web = repo == "ahanroba"
    root = checkout / ("apps/web" if web else "packages/ui")
    test = WEB_TEST if web else TEST
    component = checkout / SOURCE
    code = component.read_text()
    cases = (root / test).read_text()
    marker = "useLayoutEffect(() => {\n    const area = panel.current;"
    paths = []
    if marker not in code:
        if blob(checkout, SOURCE) != BEFORE.get(repo, SHARED):
            raise ValueError("Recheck the review focus handler")
        (root / test).write_text(observe(cases))
        row["review_failed_before"] = run_case(run, root, test, "before")
        code = replace(code, "useEffect, useId, useRef", "useEffect, useId, useLayoutEffect, useRef")
        code = replace(
            code, "useEffect(() => {\n    const area = panel.current;",
            "// Complete the handoff before another action can replace the focused review.\n  " + marker,
        )
        component.write_text(code)
        paths = [SOURCE, (root / test).relative_to(checkout)]
    elif ASSERTION not in cases:
        raise ValueError("Missing first commit focus regression")
    row["review_passed"] = run_case(run, root, test, "after")
    return paths

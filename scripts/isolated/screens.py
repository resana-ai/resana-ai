"""Exercise the public checkout manuals in Chromium and export only guide screenshots."""

from base64 import b64encode
import gzip
import json
import re
import subprocess
import sys
import tarfile
import threading
from contextlib import closing, contextmanager
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from playwright.sync_api import expect, sync_playwright

WORKSPACE = Path("/work/guides")
OUTPUT = Path("/work/output")
DESKTOP = {"width": 1440, "height": 1000}
MOBILE = {"width": 390, "height": 844}
ARABIC_SCRIPT = re.compile(r"[\u0600-\u06ff\u0750-\u077f\u0870-\u08ff\ufb50-\ufdff\ufe70-\ufeff]")


def products():
    catalog = json.loads(Path("/work/job/products.json").read_text())
    scripts = WORKSPACE / "resana-core-temp/scripts"
    guides = yaml.safe_load((scripts / "product-guides.yaml").read_text())
    books = yaml.safe_load((scripts / "fieldbook.yaml").read_text())
    result = {}
    for product in catalog.values():
        chart = product["chart"]
        folder = chart if product["area"] == "Talent" else chart + "-temp"
        code = "core" if chart == "resana-core" else chart
        assert re.fullmatch("[a-z][a-z0-9-]*", folder) and folder not in result
        assert guides[code]["group"] == product["area"]
        result[folder] = (code, guides[code], books[code])
    assert len(catalog) == 18
    assert {code for code, _, _ in result.values()} == guides.keys() == books.keys()
    return result


@contextmanager
def site(folders):
    # The checkout HTML embeds its scripts and styles. Serve only the files
    # it uses, never a whole checkout, directory listing or virtualenv.
    files = {}
    web = {"fori": "apps/manager", "jaryan": "services/jaryan-web", "masir": "masir-web"}
    for folder, (code, _, _) in folders.items():
        fonts = "src/resana_core/web/static/fonts" if code == "core" else (
            web.get(code, "apps/web") + "/public/reference"
        )
        for relative in (
            "docs/explore.html", "docs/images/resana-dark.png", "docs/images/workspace.png",
            f"{fonts}/Sora-Latin.woff2", f"{fonts}/Estedad.woff2",
        ):
            asset = WORKSPACE / folder / relative
            if asset.resolve() != asset or not asset.is_file():
                raise ValueError(f"Missing or indirect guide asset: {folder}/{relative}")
            files[f"/{folder}/{relative}"] = str(asset)

    class StaticFiles(SimpleHTTPRequestHandler):
        def translate_path(self, path):
            return files.get(urlsplit(path).path, "")

        def end_headers(self):
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; img-src 'self' data:; font-src 'self'; "
                "style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'",
            )
            super().end_headers()

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), StaticFiles) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def ready(page, lang, theme="dark"):
    direction = "ltr" if lang == "en" else "rtl"
    page.locator(f"html[lang={lang}][dir={direction}][data-theme={theme}]").wait_for()
    page.evaluate("document.fonts.ready")
    page.wait_for_function(
        """family => [...document.fonts].some(f => f.family === family && f.status === 'loaded')""",
        arg="Sora" if lang == "en" else "Estedad",
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "page overflow"
    expect(page.locator("#rail-list a[aria-current]")).to_have_count(1)


def capture(page, content):
    # Frame the entire example on pages with longer requests. Only move the
    # pointer and resize the real viewport. Never patch the page or its styles.
    page.mouse.move(0, 0)
    ready(page, "en")
    assert page.evaluate("window.scrollY === 0")
    assert page.evaluate(
        r"""() => {
          const rgb = getComputedStyle(document.body).backgroundColor.match(/\d+/g);
          return rgb?.length === 3 && rgb.every(channel => Number(channel) < 64);
        }"""
    ), "guide is not dark"
    bottom = content.evaluate("el => Math.ceil(el.getBoundingClientRect().bottom)")
    if bottom > DESKTOP["height"] - 20:
        assert bottom < 1350, "unexpectedly tall guide panel"
        page.set_viewport_size({"width": DESKTOP["width"], "height": bottom + 24})
    page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    assert content.evaluate(
        """el => {
          const box = el.getBoundingClientRect();
          return box.width > 0 && box.height > 0 && box.top >= 0 && box.bottom <= innerHeight;
        }"""
    ), "clipped guide panel"
    text = page.locator("body").inner_text()
    fields = page.locator("input:visible,select:visible").evaluate_all(
        "els => els.map(e => e.selectedOptions?.[0]?.text || e.value || e.placeholder).join(' ')"
    )
    assert text.strip() and not ARABIC_SCRIPT.search(text + fields), "mixed-language screenshot"
    return page.screenshot(type="png", animations="disabled", scale="css")


def assistant(page, folder, data, book, lang, images):
    index = 0 if lang == "en" else 1
    find = page.locator
    # The audience shortcuts must lead to the same request and workflow
    # as the assistant chapter. No request is sent to an agent or a model.
    tabs = find("#paths [role=tab]")
    expect(tabs).to_have_count(4)
    tabs.first.press("End")
    expect(tabs.last).to_have_attribute("aria-selected", "true")
    assert find("#path-detail a").evaluate_all("els => els.map(a => a.hash)") == [
        "#docker", "#kubernetes", "#ansible", "#infrastructure", "#vagrant", "#flux"
    ]
    tabs.last.press("Home")
    tabs.first.press("ArrowLeft" if lang == "fa" else "ArrowRight")
    expect(find("#path-detail pre")).to_have_text(book["prompt"][index])
    find("#path-detail a[href='#ai']").click()
    expect(find("#reader .prose-command pre")).to_have_text(book["prompt"][index])
    expect(find("#rail-list a[aria-current]")).to_have_attribute("href", "#ai")
    expect(find("#reader .chapter-art .plate-part")).to_have_count(3)
    expect(find("#reader .chapter-art svg")).to_be_visible()
    ready(page, lang)
    if lang == "en":
        images[f"{folder}/docs/images/assistant-guide.png"] = capture(
            page, find("#reader .prose-command")
        )
    find("#reader .chapter-art button").last.press("Enter")
    expect(find("#section-review h2")).to_be_focused()
    find("#rail-list a[href='#tools']").click()
    workflow = find("#section-flows select")
    expect(workflow).to_have_value(book["flow"])
    other = next((flow for flow in data["flows"] if flow["id"] != book["flow"]), data["flows"][0])
    workflow.select_option(other["id"])
    expect(find("#section-flows .flow-panel li")).to_have_count(len(other["steps"]))
    tool = data["tools"][-1][1]
    find("#section-classes input").fill(tool)
    expect(find("#section-classes .object-list a").filter(has_text=tool).first).to_be_visible()
    find("#rail-list a[href='#access']").click()
    expect(find("#section-consent p").first).to_have_text(book["connect"][index])
    expect(find("#section-scopes .right")).to_have_count(len(data["scopes"]))


def chapter(page, guide, chapters, lang):
    index = 0 if lang == "en" else 1
    find = page.locator
    find("#rail-list a[href='#tour']").click()
    for step, chapter_id in enumerate(guide["path"]):
        find("#drawing button[data-pin]").nth(step).click()
        expect(find("#feature-page")).to_have_attribute("href", "#guide/" + chapter_id)
    find("#feature-page").click()
    last = next(ch for ch in chapters if ch["id"] == guide["path"][-1])
    expect(find("#reader h1")).to_have_text(last[lang][0])
    tick = find("#reader .review-steps input").first
    tick.press("Space")
    expect(tick).to_be_checked()
    expect(find("#reader .review-meter progress")).to_have_attribute("value", "1")
    find("#reader .review-meter button").click()
    expect(tick).not_to_be_checked()
    result = find("#section-example .example-outcome p")
    expect(result).to_be_hidden()
    find("#section-example summary").click()
    expect(result).to_be_visible()
    expect(result).to_have_text(last["case"]["check"][index])
    preview = find("#reader .shot .preview")
    preview.click()
    page.wait_for_function("document.querySelector('#full[open] img')?.naturalWidth >= 1280")
    page.keyboard.press("Escape")
    expect(preview).to_be_focused()

    # On the narrow reader verify disclosure, keyboard search, direction
    # changes and deep-link continuity across the real language reload.
    page.set_viewport_size(MOBILE)
    ready(page, lang)
    find("#chapters-toggle").click()
    expect(find("#find-topic")).to_be_focused()
    page.keyboard.press("Escape")
    expect(find("#chapters")).to_be_hidden()
    page.keyboard.press("Control+k")
    expect(find("#find-topic")).to_be_focused()
    target = next(ch for ch in chapters if ch["id"] != last["id"])
    title = target[lang][0].replace("ی", "ي").replace("ک", "ك")
    find("#find-topic").fill(title)
    find(f"#rail-list a[href='#guide/{target['id']}']").click()
    expect(find("#reader h1")).to_have_text(target[lang][0])
    expect(find("#chapters")).to_be_hidden()
    find("#theme").click()
    ready(page, lang, "light")
    find("#language").click()
    alternate = "fa" if lang == "en" else "en"
    ready(page, alternate, "light")
    assert urlsplit(page.url).fragment == "guide/" + target["id"]
    expect(find("#reader h1")).to_have_text(target[alternate][0])
    find("#theme").click()
    ready(page, alternate)


def exercise(page, folder, source, lang, images):
    code, guide, book = source
    data = json.loads(page.locator("#content-data").text_content())
    assert data["id"] == code and data["book"]["prompt"] == book["prompt"]
    ready(page, lang)
    expect(page.locator("#tour h1")).to_have_text(
        guide["headline"][int(lang == "fa")], use_inner_text=True
    )
    expect(page.locator("#tour [data-iso][data-live]")).to_be_visible()
    links = page.locator("#rail-list a[href^='#guide/']").evaluate_all("els => els.map(a => a.hash)")
    assert links == ["#guide/" + item["id"] for item in data["chapters"]]
    if lang == "en":
        images[f"{folder}/docs/images/manual-dark.png"] = capture(page, page.locator("#path-detail"))
    assistant(page, folder, data, book, lang, images)
    chapter(page, guide, data["chapters"], lang)


def check(browser, origin, folder, source, lang, images):
    errors = []
    context = browser.new_context(
        viewport=DESKTOP, locale=lang, color_scheme="dark",
        reduced_motion="reduce", service_workers="block",
    )
    with closing(context):
        def local_only(route):
            if route.request.url.startswith(origin + "/") and route.request.method == "GET":
                route.continue_()
            else:
                errors.append("non-local request")
                route.abort()

        context.route("**/*", local_only)
        page = context.new_page()
        page.set_default_timeout(8000)
        page.on("pageerror", lambda _: errors.append("JavaScript error"))
        page.on("console", lambda msg: errors.append("console error") if msg.type == "error" else None)
        page.on("response", lambda res: errors.append(f"HTTP {res.status}") if res.status >= 400 else None)
        page.goto(f"{origin}/{folder}/docs/explore.html?lang={lang}")
        exercise(page, folder, source, lang, images)
        assert not errors, errors[:3]


def pack(images):
    target = OUTPUT / "screens.tar.gz"
    partial = OUTPUT / "screens.tar.gz.part"
    with (
        partial.open("wb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as zipped,
        tarfile.open(fileobj=zipped, mode="w|") as archive,
    ):
        for path, png in sorted(images.items()):
            info = tarfile.TarInfo(path)
            info.size = len(png)
            archive.addfile(info, BytesIO(png))
    partial.replace(target)
    return sha256(target.read_bytes()).hexdigest()


def visual_changes(browser, images):
    """Decode both screenshots in Chromium and report changed bounds for review."""
    result = {}
    with closing(browser.new_context(service_workers="block")) as context:
        page = context.new_page()
        for path, png in sorted(images.items()):
            previous = (WORKSPACE / path).read_bytes()
            if previous == png:
                continue
            result[path] = page.evaluate(
                """async sources => {
                  const pair = await Promise.all(sources.map(async src => {
                    const image = new Image();
                    image.src = 'data:image/png;base64,' + src;
                    await image.decode();
                    const {naturalWidth:w, naturalHeight:h} = image;
                    const canvas = new OffscreenCanvas(w, h);
                    const ctx = canvas.getContext('2d');
                    ctx.drawImage(image, 0, 0);
                    return {w, h, rgba:ctx.getImageData(0, 0, w, h).data};
                  }));
                  const [a, b] = pair;
                  const sizes = pair.map(p => [p.w, p.h]);
                  if (a.w !== b.w || a.h !== b.h) return {sizes};
                  let pixels = 0, max = 0, left = a.w, top = a.h, right = -1, bottom = -1;
                  for (let pos = 0; pos < a.rgba.length; pos += 4) {
                    let delta = 0;
                    for (let c = pos; c < pos + 4; c++) {
                      delta = Math.max(delta, Math.abs(a.rgba[c] - b.rgba[c]));
                    }
                    if (!delta) continue;
                    const index = pos / 4, x = index % a.w, y = Math.floor(index / a.w);
                    pixels++;
                    max = Math.max(max, delta);
                    left = Math.min(left, x);
                    top = Math.min(top, y);
                    right = Math.max(right, x);
                    bottom = Math.max(bottom, y);
                  }
                  return {sizes, pixels, max, bounds:pixels ? [left, top, right, bottom] : null};
                }""",
                [b64encode(item).decode("ascii") for item in (previous, png)],
            )
    return result


def inventories(folders, images):
    """Prepare the exact candidate for visual review, leaving approved hashes alone."""
    for path, png in images.items():
        destination = WORKSPACE / path
        if destination.resolve() != destination or not destination.is_file():
            raise ValueError("Expected an existing guide screenshot")
        destination.write_bytes(png)
    result = {}
    for folder in folders:
        repo = WORKSPACE / folder
        target = OUTPUT / f"{folder}-inventory.json"
        subprocess.run(
            [
                sys.executable, "-I", ".github/scripts/check_readmes.py", ".",
                "--front-page", "--inventory", target,
            ],
            cwd=repo, check=True,
        )
        before = json.loads((repo / ".github/readme-images.json").read_bytes())
        after = json.loads(target.read_bytes())
        result[folder] = sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))
    return result


def main():
    report = {"ok": False, "verified": [], "languages": ["en", "fa"], "images": 0}
    images = {}
    try:
        folders = products()
        with site(folders) as origin, sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path="/usr/bin/chromium", headless=True)
            with closing(browser):
                report["chromium"] = browser.version
                for folder, source in folders.items():
                    for lang in report["languages"]:
                        report["checking"] = f"{folder}/{lang}"
                        check(browser, origin, folder, source, lang, images)
                    print(f"{folder} verified en/fa")
                    report["verified"].append(folder)
                report["checking"] = "visual review"
                report["pixel_changes"] = visual_changes(browser, images)
                report["checking"] = "reader interactions"
                sys.path.insert(0, str(Path(__file__).resolve().parent))
                from reader_checks import assess

                assess(browser, origin, folders, report)
        del report["checking"]
        assert len(images) == len({sha256(png).digest() for png in images.values()}) == 36
        # Flag candidates for visual review. Publication and updating the
        # repositories' reviewed image inventories remain separate decisions.
        report["changed"] = [
            path for path, png in sorted(images.items())
            if (WORKSPACE / path).read_bytes() != png
        ]
        report["needs_review"] = inventories(folders, images)
        report.update(ok=True, images=len(images), sha256=pack(images))
    except Exception as exc:
        if "checking" in report:
            exc.add_note("Guide check failed for " + report["checking"])
        report["failure"] = type(exc).__name__
        raise
    finally:
        (OUTPUT / "screens.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()

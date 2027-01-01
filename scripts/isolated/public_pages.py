"""Exercise the public Next.js site with a fresh visitor for each locale and device."""

from urllib.parse import urlsplit

from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout, expect


HIRE = {"niroo", "kadr", "ahanroba", "moaref", "pazir", "fori"}
ENGLISH = {"niroo", "kadr", "ahanroba"}
ENTRY = {"kadr": "/signin", "ahanroba": "/login"}
REFERENCE = "/reference/index.html"
STATIONS = ("handbook", "workflows", "api")


class CheckFailed(Exception):
    pass


def require(ok, code):
    if not ok:
        raise CheckFailed(code)


# Check horizontal clipping in the viewport and at overflow boundaries. A long
# dropdown can scroll vertically. Its currently targeted row must also receive hits.
GEOMETRY = """(nodes, hit) => {
  for (const el of nodes) {
    const r = el.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) return 'empty_control';
    if (r.left < -1 || r.right > innerWidth + 1) return 'outside_width';
    if (el.clientWidth && el.scrollWidth > el.clientWidth + 2) return 'clipped_label';
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      if (getComputedStyle(p).overflowX === 'visible' || !p.clientWidth) continue;
      const b = p.getBoundingClientRect();
      if (r.left < b.left - 2 || r.right > b.right + 2) return 'clipped_control';
    }
    if (hit) {
      const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
      if (!top || !el.contains(top)) return 'obscured_control';
    }
  }
  return nodes.length ? '' : 'missing_control';
}"""


def fits(nodes, hit=False):
    issue = nodes.evaluate_all(GEOMETRY, hit)
    require(not issue, issue)


def layout(page):
    page.evaluate("""async () => {
      await document.fonts.ready;
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    }""")
    require(page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), "overflow")


def tab_to(page, item):
    # Use the actual tab sequence, including any skip link and compact header controls.
    for _ in range(45):
        if item.evaluate("node => node === document.activeElement"):
            return
        page.keyboard.press("Tab")
    raise CheckFailed("tab_unreachable")


def scene(stage):
    svg = stage.locator("svg.iso-scene[data-live]")
    svg.wait_for()
    pieces = svg.locator(".iso-piece[data-part]")
    count = pieces.count()
    require(count >= 3 and svg.locator(".iso-piece path").count() > 0, "missing_drawing")
    # Compare actual projected shapes after mount. Focus styling is allowed.
    still = svg.evaluate("""async svg => {
      if (!matchMedia('(prefers-reduced-motion: reduce)').matches) return false;
      const pose = () => [...svg.querySelectorAll('.iso-piece,.iso-cube')]
        .map(node => node.getAttribute('transform')).join('|');
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
      await frame();
      const before = pose();
      for (let n = 0; n < 5; n++) await frame();
      return before === pose();
    }""")
    require(still, "reduced_motion")
    return count


def destination(page, origin, lang, section):
    path = f"{REFERENCE}?lang={lang}&section={section}"
    page.wait_for_url(origin + path)
    page.locator(f'#modes button[data-section="{section}"][aria-pressed="true"]').wait_for()
    page.locator(f'#workmap [data-station="{section}"][aria-pressed="true"]').wait_for()
    require(page.locator("html").get_attribute("lang") == lang, "reference_locale")
    layout(page)


def menu(page, origin, row, native, phone):
    lang, counts = row["locale"], row["counts"]
    toggle = page.locator("nav details > summary:visible" if native else ".feature-menu-trigger:visible")
    toggle.wait_for()
    header = toggle.locator("xpath=ancestor::*[self::header or self::nav[contains(@class,'public-nav')]][1]")
    controls = header.locator("a[href]:visible, button:visible, summary:visible")
    counts["header_controls"] = controls.count()
    fits(controls)
    fits(toggle, hit=True)
    if not phone:
        tab_to(page, toggle)
    panel = page.locator("nav details[open]" if native else '[role="menu"]:visible')
    links = panel.locator("a[href]:visible")

    def open_menu():
        if phone:
            toggle.tap()
        else:
            page.keyboard.press("ArrowDown")
        links.first.wait_for()
        layout(page)
        if not phone:
            query = panel.locator('input[type="search"]:visible')
            if query.count():
                expect(query).to_be_focused()
                page.keyboard.press("ArrowDown")
            expect(links.first).to_be_focused()

    open_menu()
    counts["menu_links"] = links.count()
    counts["chapters"] = panel.locator('a[href*="section=handbook&item="]').count()
    require(counts["chapters"] > 0, "missing_chapters")
    fits(links)
    if not phone:
        page.keyboard.press("End")
        expect(links.last).to_be_focused()
        fits(links.last, hit=True)
    page.keyboard.press("Escape")
    panel.wait_for(state="hidden")
    expect(toggle).to_be_focused()
    row["steps"].append("menu_escape")

    open_menu()
    href = f"{REFERENCE}?lang={lang}&section=handbook"
    handbook = panel.locator(f'a[href="{href}"]')
    handbook.wait_for()
    if phone:
        handbook.tap()
    else:
        for index in range(counts["menu_links"]):
            if handbook.evaluate("node => document.activeElement === node"):
                break
            page.keyboard.press("ArrowDown")
            expect(links.nth(index + 1)).to_be_focused()
        expect(handbook).to_be_focused()
        fits(handbook, hit=True)
        page.keyboard.press("Enter")
    destination(page, origin, lang, "handbook")
    row["steps"].append("menu_handbook")


def illustrations(page, origin, row, native, phone):
    lang, counts = row["locale"], row["counts"]
    hero = page.locator(
        ".iso-stage:has(> button[data-pin]):visible" if native
        else '.iso-figure[data-size="hero"] .iso-stage:visible'
    ).first
    hero.scroll_into_view_if_needed()
    counts["hero_pieces"] = scene(hero)
    pins = hero.locator("button[aria-pressed]:visible")
    counts["hero_controls"] = pins.count()
    require(counts["hero_controls"] >= 3, "missing_hero_controls")
    fits(pins)
    if not phone:
        tab_to(page, pins.first)
    for index in range(counts["hero_controls"]):
        pin = pins.nth(index)
        if phone:
            pin.tap()
        else:
            if index:
                page.keyboard.press("ArrowLeft" if lang == "fa" else "ArrowRight")
            expect(pin).to_be_focused()
            fits(pin, hit=True)
            page.keyboard.press("Enter")
        expect(pin).to_have_attribute("aria-pressed", "true")
        expect(hero.locator('button[aria-pressed="true"]')).to_have_count(1)
    row["steps"].append("hero_selection")

    hub = page.locator("#resource-map")
    hub.scroll_into_view_if_needed()
    counts["guide_pieces"] = scene(hub)
    links = hub.locator("ol a[href]")
    targets = hub.locator("a[data-pin]")
    counts["guide_links"], counts["guide_pins"] = links.count(), targets.count()
    require(links.count() == targets.count() == len(STATIONS), "guide_count")
    fits(links)
    fits(targets)
    for index, section in enumerate(STATIONS):
        pin, link = targets.nth(index), links.nth(index)
        href = f"{REFERENCE}?lang={lang}&section={section}"
        require(pin.get_attribute("data-pin") == section, "guide_order")
        require(pin.get_attribute("href") == link.get_attribute("href") == href, "guide_pair")
        require(bool(pin.get_attribute("aria-label") and link.inner_text().strip()), "guide_label")
    layout(page)
    row["steps"].append("guide_pairs")
    workflow = targets.nth(1)
    if phone:
        workflow.tap()
    else:
        tab_to(page, targets.first)
        page.keyboard.press("Tab")
        expect(workflow).to_be_focused()
        expect(links.nth(1)).to_have_attribute("data-active", "true")
        fits(workflow, hit=True)
        page.keyboard.press("Enter")
    destination(page, origin, lang, "workflows")
    row["steps"].append("illustrated_workflows")


def visit(context, origin, product, row, phone):
    # No external navigation, analytics, or requests to other local applications.
    context.route("**/*", lambda route: (
        route.continue_() if route.request.url.startswith(origin + "/") else route.abort()
    ))
    page = context.new_page()
    page.set_default_timeout(6500)
    page.set_default_navigation_timeout(18000)
    counts = row["counts"]
    counts["page_errors"] = 0

    def page_error(_error):
        counts["page_errors"] += 1

    page.on("pageerror", page_error)
    lang = row["locale"]
    for attempt in range(2):
        response = page.goto(origin + row["path"])
        require(response is not None and response.status == 200, "landing_response")
        heading = page.locator("h1:visible").first
        heading.wait_for()
        require(heading.inner_text().strip(), "empty_heading")
        expect(page.locator("html")).to_have_attribute("lang", lang)
        expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
        page.locator(".iso-stage svg.iso-scene[data-live]").first.wait_for()
        layout(page)
        counts["headings"] = page.locator("h1:visible").count()
        row["steps"].append("landing" if attempt == 0 else "return_landing")
        if attempt == 0:
            menu(page, origin, row, product in HIRE, phone)
        else:
            illustrations(page, origin, row, product in HIRE, phone)
    require(counts["page_errors"] == 0, "page_error")


def exercise(browser, origin, product, report):
    """Run all four contexts. Never retain page text, exception details or request URLs."""
    origin = origin.rstrip("/")
    parsed = urlsplit(origin)
    require(parsed.hostname in {"localhost", "127.0.0.1", "::1"} and parsed.scheme in {"http", "https"}
            and not (parsed.path or parsed.query or parsed.fragment or parsed.username), "loopback_origin")
    cases = report["public_pages"] = []
    for lang in ("en", "fa"):
        prefix = "" if lang == ("en" if product in ENGLISH else "fa") else "/" + lang
        for width, height in ((1440, 900), (375, 844)):
            phone = width == 375
            row = {
                "locale": lang, "width": width, "height": height,
                "path": prefix + ENTRY.get(product, "") or "/",
                "steps": [], "counts": {}, "passed": False,
            }
            cases.append(row)
            context = None
            try:
                context = browser.new_context(
                    viewport={"width": width, "height": height}, is_mobile=phone, has_touch=phone,
                    locale=lang, reduced_motion="reduce", service_workers="block",
                )
                visit(context, origin, product, row, phone)
                row["passed"] = True
            except CheckFailed as exc:
                row["error"] = exc.args[0]
            except BrowserTimeout:
                row["error"] = "timeout"
            except AssertionError:
                row["error"] = "control_state"
            except BrowserError:
                row["error"] = "browser"
            finally:
                if context is not None:
                    context.close()
    if not all(case["passed"] for case in cases):
        raise RuntimeError("public_pages_failed")

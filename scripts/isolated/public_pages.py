"""Exercise the public Next.js site with a fresh visitor for each locale and device."""

from http.client import HTTPConnection
import re
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout, expect


HIRE = {"niroo", "kadr", "ahanroba", "moaref", "pazir", "fori"}
ENGLISH = {"niroo", "kadr", "ahanroba"}
ENTRY = {"kadr": "/signin", "ahanroba": "/login"}
REFERENCE = "/reference/index.html"
STATIONS = ("handbook", "workflows", "api")
NAVIGATION_MS = 18_000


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


def destination(page, origin, row, section, link, phone):
    """Observe navigation before the gesture, including a fast local document commit."""
    lang, counts = row["locale"], row["counts"]
    target = f"{origin}{REFERENCE}?lang={lang}&section={section}"
    require(link.evaluate("node => node.href") == target, "reference_target")
    counts[section + "_requests"] = counts[section + "_responses"] = 0

    def requested(request):
        if request.is_navigation_request() and request.url == target:
            counts[section + "_requests"] += 1

    def responded(response):
        if response.request.is_navigation_request() and response.url == target:
            counts[section + "_responses"] += 1
            if not response.ok:
                counts[section + "_http_errors"] = counts.get(section + "_http_errors", 0) + 1

    page.on("request", requested)
    page.on("response", responded)
    try:
        row["step"] = section + "_activate"
        with page.expect_event(
            "framenavigated", predicate=lambda frame: frame == page.main_frame and frame.url == target,
            timeout=NAVIGATION_MS,
        ):
            if phone:
                link.tap()
            else:
                page.keyboard.press("Enter")
            row["step"] = section + "_commit"
        row["step"] = section + "_load"
        page.wait_for_load_state("load")
    finally:
        page.remove_listener("request", requested)
        page.remove_listener("response", responded)
    require(page.url == target, "reference_url")
    require(not counts.get(section + "_http_errors"), "reference_response")
    row["step"] = section + "_mode"
    page.locator(f'#modes button[data-section="{section}"][aria-pressed="true"]').wait_for()
    row["step"] = section + "_station"
    page.locator(f'#workmap [data-station="{section}"][aria-pressed="true"]').wait_for()
    require(page.locator("html").get_attribute("lang") == lang, "reference_locale")
    layout(page)


def menu(page, origin, row, native, phone):
    lang, counts = row["locale"], row["counts"]
    row["step"] = "menu_trigger"
    toggle = page.locator("nav details > summary:visible" if native else ".feature-menu-trigger:visible")
    toggle.wait_for()
    header = toggle.locator("xpath=ancestor::*[self::header or self::nav[contains(@class,'public-nav')]][1]")
    # A skip link that only appears on focus must be measured while focused.
    skip = header.locator('a.sr-only[href="#main"]')
    if skip.count():
        row["step"] = "skip_link"
        expect(skip).to_have_count(1)
        tab_to(page, skip)
        expect(skip).to_be_focused()
        expect(page.locator("#main")).to_have_count(1)
        require(bool(skip.inner_text().strip()), "unlabeled_skip")
        fits(skip, hit=True)
        row["steps"].append("skip_link")
        # Release the focus-only overlay before testing the ordinary header.
        page.keyboard.press("Tab")
        expect(skip).not_to_be_focused()
        layout(page)
    row["step"] = "header_geometry"
    controls = header.locator('a[href]:not(.sr-only[href="#main"]):visible, button:visible, summary:visible')
    counts["header_controls"] = controls.count()
    fits(controls)
    fits(toggle, hit=True)
    if not phone:
        tab_to(page, toggle)
    panel = page.locator("nav details[open]" if native else '[role="menu"]:visible')
    links = panel.locator("a[href]:visible")

    def open_menu(phase):
        row["step"] = phase + "_trigger"
        if phone:
            toggle.tap()
        else:
            page.keyboard.press("ArrowDown")
        row["step"] = phase + "_links"
        links.first.wait_for()
        layout(page)
        if not phone:
            row["step"] = phase + "_focus"
            query = panel.locator('input[type="search"]:visible')
            if query.count():
                expect(query).to_be_focused()
                page.keyboard.press("ArrowDown")
            expect(links.first).to_be_focused()

    open_menu("open")
    row["step"] = "menu_geometry"
    counts["menu_links"] = links.count()
    counts["chapters"] = panel.locator('a[href*="section=handbook&item="]').count()
    require(counts["chapters"] > 0, "missing_chapters")
    fits(links)
    if not phone:
        row["step"] = "menu_end"
        page.keyboard.press("End")
        expect(links.last).to_be_focused()
        fits(links.last, hit=True)
    row["step"] = "menu_escape"
    page.keyboard.press("Escape")
    panel.wait_for(state="hidden")
    expect(toggle).to_be_focused()
    row["steps"].append("menu_escape")

    open_menu("reopen")
    row["step"] = "handbook_link"
    href = f"{REFERENCE}?lang={lang}&section=handbook"
    handbook = panel.locator(f'a[href="{href}"]')
    handbook.wait_for()
    if not phone:
        row["step"] = "handbook_focus"
        for index in range(counts["menu_links"]):
            if handbook.evaluate("node => document.activeElement === node"):
                break
            page.keyboard.press("ArrowDown")
            expect(links.nth(index + 1)).to_be_focused()
        expect(handbook).to_be_focused()
        fits(handbook, hit=True)
    destination(page, origin, row, "handbook", handbook, phone)
    row["steps"].append("menu_handbook")


def illustrations(page, origin, row, native, phone):
    lang, counts = row["locale"], row["counts"]
    row["step"] = "hero_live"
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
        row["step"] = "hero_tab"
        tab_to(page, pins.first)
    for index in range(counts["hero_controls"]):
        row["step"] = "hero_select"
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
        counts["hero_selected"] = index + 1
    row["steps"].append("hero_selection")

    row["step"] = "guide_live"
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
    if not phone:
        row["step"] = "workflows_focus"
        tab_to(page, targets.first)
        page.keyboard.press("Tab")
        expect(workflow).to_be_focused()
        expect(links.nth(1)).to_have_attribute("data-active", "true")
        fits(workflow, hit=True)
    destination(page, origin, row, "workflows", workflow, phone)
    row["steps"].append("illustrated_workflows")


def visit(context, origin, product, row, phone):
    # No external navigation, analytics, or requests to other local applications.
    context.route("**/*", lambda route: (
        route.continue_() if route.request.url.startswith(origin + "/") else route.abort()
    ))
    page = context.new_page()
    page.set_default_timeout(6500)
    page.set_default_navigation_timeout(NAVIGATION_MS)
    counts = row["counts"]
    counts["page_errors"] = 0

    def page_error(_error):
        counts["page_errors"] += 1

    def document(response):
        if response.request.is_navigation_request():
            counts["status_" + str(response.status)] = counts.get("status_" + str(response.status), 0) + 1
            if response.status in (301, 302, 303, 307, 308):
                hops = row.setdefault("redirects", [])
                if len(hops) < 4:
                    def kind(url):
                        path = urlsplit(url).path
                        if re.fullmatch(r"/(?:(?:en|fa)/)?(?:signin|login|docs)?/?", path):
                            return path
                        return "other"
                    location = urljoin(response.url, response.headers.get("location", ""))
                    hops.append({"from": kind(response.url), "to": kind(location),
                                 "same_path": urlsplit(response.url).path == urlsplit(location).path,
                                 "identical": location == response.url,
                                 "query": bool(urlsplit(location).query)})

    page.on("response", document)
    page.on("pageerror", page_error)
    lang = row["locale"]
    for attempt in range(2):
        row["step"] = "landing" if attempt == 0 else "return_landing"
        response = page.goto(origin + row["path"])
        require(response is not None and response.status == 200, "landing_response")
        row["step"] = "heading"
        heading = page.locator("h1:visible").first
        heading.wait_for()
        require(heading.inner_text().strip(), "empty_heading")
        row["step"] = "language"
        expect(page.locator("html")).to_have_attribute("lang", lang)
        expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
        row["step"] = "drawing"
        page.locator(".iso-stage svg.iso-scene[data-live]").first.wait_for()
        layout(page)
        counts["headings"] = page.locator("h1:visible").count()
        row["steps"].append("landing" if attempt == 0 else "return_landing")
        if attempt == 0:
            menu(page, origin, row, product in HIRE, phone)
        else:
            illustrations(page, origin, row, product in HIRE, phone)
    require(counts["page_errors"] == 0, "page_error")


def landing_routes(parsed, product, report):
    """Compare public language routing on the two loopback browser origins."""
    entry = ENTRY[product]
    paths = [entry, "/en" + entry, "/fa" + entry, "/docs", "/fa/docs"]
    samples = report["landing_routes"] = []
    for host in ("127.0.0.1", "localhost"):
        for path in paths:
            connection = HTTPConnection(host, parsed.port, timeout=15)
            try:
                connection.request("GET", path, headers={"Accept": "text/html",
                                   "Accept-Language": "fa" if path.startswith("/fa") else "en"})
                response = connection.getresponse()
                dest = urlsplit(response.getheader("Location", ""))
                samples.append({
                    "host": host, "path": path, "status": response.status,
                    "to": dest.path if dest.path in paths else None,
                    "same": dest.hostname == host and dest.path == path,
                })
                response.read()
            finally:
                connection.close()


def exercise(browser, origin, product, report):
    """Run all four contexts. Never retain page text, exception details or request URLs."""
    origin = origin.rstrip("/")
    parsed = urlsplit(origin)
    require(parsed.hostname in {"localhost", "127.0.0.1", "::1"} and parsed.scheme in {"http", "https"}
            and not (parsed.path or parsed.query or parsed.fragment or parsed.username), "loopback_origin")
    if product in ENTRY:
        landing_routes(parsed, product, report)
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
                row.pop("step", None)
                row["passed"] = True
            except CheckFailed as exc:
                row["error"] = exc.args[0]
            except BrowserTimeout:
                row["error"] = "timeout"
            except AssertionError:
                row["error"] = "control_state"
            except BrowserError as exc:
                row["error"] = "browser"
                detail = str(exc)
                reason = re.search(r"net::(ERR_[A-Z_]{2,60})\b", detail)
                if reason:
                    row["reason"] = reason[1]
                elif "strict mode violation" in detail:
                    row["reason"] = "ambiguous_selector"
                elif "interrupted by another navigation" in detail:
                    row["reason"] = "navigation_interrupted"
                elif "Execution context was destroyed" in detail:
                    row["reason"] = "navigation_replaced_page"
            finally:
                if context is not None:
                    context.close()
    if not all(case["passed"] for case in cases):
        raise RuntimeError("public_pages_failed")

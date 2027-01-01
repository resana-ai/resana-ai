"""Read-only product navigation after the existing career detail handoff."""

import json
import re
from urllib.parse import urljoin, urlsplit

from playwright.async_api import expect

from actions import PRODUCT, snapshot
from progress import REPORT, mark, write


# The populated list, sidebar entry and four independently expected panel routes.
LIST, ENTRY, TARGETS = {
    "jaryan": (
        "/tracker?view=list", "/tracker",
        ("/tracker/new", "/jobs", "/tracker?view=archived", "/tracker?view=reminders"),
    ),
    "masir": (
        "/saved?view=own", "/saved",
        ("/resources", "/methodology", "/saved", "/week"),
    ),
    "jooya": (
        "/applications", "/applications",
        ("/approvals", "/opportunities", "/reports", "/settings/employers"),
    ),
}[PRODUCT]


def save(row, step):
    # Only this module's fixed labels, counters and verdicts leave the browser.
    row["step"] = step
    data = json.loads(REPORT.read_text())
    cases = data["products"][PRODUCT].setdefault("workspace_views", {})
    cases[f"{row['locale']}-{row['width']}"] = row
    write(data)


async def layout(page):
    await page.evaluate("""async () => {
        await document.fonts.ready;
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    }""")
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


async def fit(node, *, target=True):
    # Inspect the real focused rectangle, without scrolling a missed target into view.
    assert await node.evaluate("""(el, target) => {
        const boxes = [...el.getClientRects()].filter(r => r.width > 1 && r.height > 1);
        if (!boxes.length || (el.clientWidth && el.scrollWidth > el.clientWidth + 2)) return false;
        return boxes.every(r => {
            if (r.left < -1 || r.right > innerWidth + 1) return false;
            if (!target) return true;
            const center = document.elementFromPoint(r.left+r.width/2, r.top+r.height/2);
            return center && el.contains(center);
        });
    }""", target)


async def tab_to(page, target, *, backwards=False):
    await expect(target).to_be_visible()
    for _ in range(64):
        if await target.evaluate("el => el === document.activeElement"):
            await fit(target)
            return
        await page.keyboard.press("Shift+Tab" if backwards else "Tab")
    raise AssertionError("unreachable-control")


async def use(page, target, phone):
    if phone:
        await target.tap()
    else:
        await tab_to(page, target)
        await page.keyboard.press("Enter")


async def ready(page, url, lang):
    await expect(page).to_have_url(url, timeout=15_000)
    html = page.locator("html")
    await expect(html).to_have_attribute("lang", lang)
    await expect(html).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
    main = page.locator("main:visible")
    await expect(main).to_have_count(1)
    await expect(main.locator("h1:visible")).to_have_count(1, timeout=15_000)
    await expect(main.locator("h1:visible")).to_have_text(re.compile(r"\S"))
    await layout(page)
    return main


async def load_list(page, url, lang):
    response = await page.goto(url, wait_until="domcontentloaded")
    assert response and response.status == 200
    main = await ready(page, url, lang)
    await expect(main.locator('figure[data-size="panel"]:visible .iso-scene[data-live]')).to_be_visible()
    return main


async def follow(page, target, url, phone, row):
    # Next can reuse a prefetched page, so check rendered state as well as responses.
    expected = urlsplit(url)[:3]
    statuses = []

    def observe(response):
        if response.request.resource_type in {"document", "fetch"} and urlsplit(response.url)[:3] == expected:
            statuses.append(response.status)

    page.on("response", observe)
    try:
        await use(page, target, phone)
        return await ready(page, url, row["locale"])
    finally:
        page.remove_listener("response", observe)
        failures = [status for status in statuses if not 200 <= status < 400]
        if failures:
            row["target_status"] = failures[0]
            raise AssertionError("destination-http")


async def menu(page, trigger, phone, web):
    await expect(trigger).to_have_accessible_name(re.compile(r"\S"))
    await use(page, trigger, phone)
    panel = page.locator('[role="menu"]:visible')
    await expect(panel).to_have_count(1)
    await layout(page)
    await fit(panel, target=False)
    links = panel.locator("a[hreflang]")
    languages = await links.count()
    if languages:
        assert languages == 2
        for lang in ("en", "fa"):
            href = await panel.locator(f'a[hreflang="{lang}"]').get_attribute("href")
            assert href and urljoin(page.url, href) == web + ("/en" if lang == "en" else "") + LIST
    items = panel.locator('[role^="menuitem"]:not([aria-disabled="true"]):visible')
    assert await items.count() >= 1
    for key, item in (("End", items.last), ("Home", items.first)):
        await page.keyboard.press(key)
        await expect(item).to_be_focused()
        await fit(item)
    await page.keyboard.press("Escape")
    await expect(panel).to_be_hidden()
    await expect(trigger).to_be_focused()
    await fit(trigger)
    return bool(languages)


async def header_menus(page, web, phone, row):
    header = page.locator("header.workspace-header:visible")
    controls = header.locator('button[aria-haspopup="menu"]:visible')
    expected = 3 if phone and PRODUCT == "jooya" else 4
    await expect(controls).to_have_count(expected)
    for control in await header.locator("button:visible").all():
        await fit(control)
    languages = 0
    for trigger in await controls.all():
        languages += await menu(page, trigger, phone, web)
        row["menus"] += 1
    assert languages == 1


async def rail(page, web, prefix, phone, row):
    if phone:
        opener = page.locator('.workspace-brand button[aria-haspopup="dialog"]:visible')
        await opener.tap()
        container = page.locator('[role="dialog"]:visible').filter(has=page.locator(".workspace-nav"))
        await expect(container).to_be_visible()
        if PRODUCT == "jooya":
            # Jooya relocates the account menu into its drawer on narrow screens.
            account = container.locator('[data-slot="drawer-brand"] button[aria-haspopup="menu"]')
            await menu(page, account, True, web)
            await expect(container).to_be_visible()
            row["menus"] += 1
    else:
        container = page.locator("#workspace-rail:visible")
    nav = container.locator(".workspace-nav")
    field = nav.locator('input[type="search"]')
    expected = "جست‌وجو در منو" if row["locale"] == "fa" else "Search navigation"
    await expect(field).to_have_accessible_name(expected)
    if phone:
        await field.tap()
    else:
        await tab_to(page, field)
    links = nav.locator("ul a[href]:visible")
    active = nav.locator(f'ul a[aria-current="page"][href="{prefix + ENTRY}"]')
    await expect(active).to_have_count(1)
    label = (await active.locator("span.truncate").inner_text()).strip()
    size = await links.count()
    assert label and size >= {"jaryan": 7, "masir": 14, "jooya": 14}[PRODUCT]
    # There may be a Copilot entry between the filter and the first section.
    await tab_to(page, links.first)
    for index in range(size):
        if index:
            await page.keyboard.press("Tab")
        link = links.nth(index)
        await expect(link).to_be_focused()
        await expect(link).to_have_accessible_name(re.compile(r"\S"))
        await fit(link)
        if phone:
            await link.tap(trial=True)
        row["rail_links"] += 1
    for index in reversed(range(size - 1)):
        await page.keyboard.press("Shift+Tab")
        await expect(links.nth(index)).to_be_focused()
        await fit(links.nth(index))
    await tab_to(page, field, backwards=True)
    await field.fill(label)
    await expect(active).to_be_visible()
    await expect(links).not_to_have_count(size)
    await field.fill("Unlisted section 8435")
    await expect(links).to_have_count(0)
    await expect(nav.get_by_role("status")).to_be_visible()
    await page.keyboard.press("Escape")
    await expect(field).to_have_value("")
    await expect(field).to_be_focused()
    await expect(links).to_have_count(size)
    if phone:
        await page.keyboard.press("Escape")
        await expect(container).to_be_hidden()
        await expect(opener).to_be_focused()
    return label


async def command(page, label, phone):
    trigger = page.locator(".workspace-header :is(.rcp-field,.rcp-compact):visible")
    if phone:
        await trigger.tap()
    else:
        await tab_to(page, trigger, backwards=True)
        await page.keyboard.press("Enter")
    field = page.locator(".rcp-input:visible")
    clear = page.locator(".rcp-clear:visible")
    dismiss = page.locator(".rcp-dismiss:visible")
    await expect(field).to_be_focused()
    await field.fill(label)
    matches = page.locator('.rcp-option[data-kind="link"] .rcp-text')
    await expect(matches.filter(has_text=re.compile("^" + re.escape(label) + "$"))).to_be_visible()
    await field.fill("Unlisted section 8435")
    empty = page.locator(".rcp-empty:visible")
    await expect(empty).to_be_visible()
    if phone:
        await empty.tap()
    else:
        await empty.click()
    await expect(field).to_be_focused()
    for key, item in (("Tab", clear), ("Tab", dismiss), ("Shift+Tab", clear)):
        await page.keyboard.press(key)
        await expect(item).to_be_focused()
        await fit(item)
    await use(page, clear, phone)
    await expect(field).to_have_value("")
    await expect(field).to_be_focused()
    await expect(page.locator(".rcp-empty")).to_be_hidden()
    for item in (dismiss, field):
        await page.keyboard.press("Tab")
        await expect(item).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(field).to_be_hidden()
    await expect(trigger).to_be_focused()
    await fit(trigger)
    # Browser default focus handling runs after mousedown, even on the backdrop.
    scrim = page.locator(".rcp-scrim:visible")
    await use(page, trigger, phone)
    await expect(field).to_be_focused()
    if phone:
        await scrim.tap(position={"x": 6, "y": 6})
    else:
        await scrim.click(position={"x": 6, "y": 6})
    await expect(field).to_be_hidden()
    await expect(trigger).to_be_focused()


async def return_via_search(page, base, label, phone, row):
    """Open the list from its detail page using the real navigation result."""
    trigger = page.locator(".workspace-header :is(.rcp-field,.rcp-compact):visible")
    await expect(trigger).to_be_enabled()
    if phone:
        await trigger.tap()
    else:
        await page.keyboard.press("Control+k")
    field = page.locator(".rcp-input:visible")
    await expect(field).to_be_focused()
    await field.fill(label)
    text = page.locator(".rcp-text").filter(has_text=re.compile("^" + re.escape(label) + "$"))
    result = page.locator('.rcp-option[data-kind="link"]').filter(has=text)
    await expect(result).to_have_count(1)
    if phone:
        await result.tap()
    else:
        # The combobox keeps DOM focus. Never submit a different option or an AI action.
        for _ in range(await page.locator(".rcp-option").count()):
            if await result.get_attribute("aria-selected") == "true":
                break
            await page.keyboard.press("ArrowDown")
        await expect(result).to_have_attribute("aria-selected", "true")
        identifier = await result.get_attribute("id")
        assert identifier
        await expect(field).to_have_attribute("aria-activedescendant", identifier)
        await expect(field).to_be_focused()
        await page.keyboard.press("Enter")
    await expect(field).to_be_hidden()
    main = await ready(page, base + ENTRY, row["locale"])
    await expect(main.locator('figure[data-size="panel"]:visible .iso-scene[data-live]')).to_be_visible()
    row["search_return"] = True


def record_paths(rows, records):
    if PRODUCT == "jaryan":
        keys = [records["item"]]
        selected = keys[0]
    elif PRODUCT == "masir":
        books = [r for r in rows["library_items"] if r["title"] in records]
        assert len(books) == 3
        keys = [str(r["id"]) for r in books]
        selected, = [str(r["id"]) for r in books if r["progress"] == 40]
    else:
        assert len(records["applications"]) == 2
        # Pending drafts live in the approval inbox. History excludes them.
        cancelled, = [key for key, status in records["applications"].items() if status == "cancelled"]
        draft, = [key for key, status in records["applications"].items() if status == "draft"]
        pending, = [card for card in rows["approval_cards"]
                    if str(card["submission_id"]) == draft and card["decision"] == "pending"]
        return {ENTRY + "/" + cancelled}, ENTRY + "/" + cancelled, "/approvals/" + str(pending["id"])
    return {ENTRY + "/" + key for key in keys}, ENTRY + "/" + selected


async def records_and_detail(page, main, base, paths, phone, row):
    expected, chosen = paths[:2]
    links = main.locator(f'li a[href*="{ENTRY}/"]:visible').filter(has=page.locator("bdi"))
    await expect(links).to_have_count(len(expected))
    actual = await links.evaluate_all("items => items.map(el => el.href)")
    assert set(actual) == {base + path for path in expected}
    await tab_to(page, links.first)
    for index in range(len(actual)):
        if index:
            await page.keyboard.press("Tab")
        link = links.nth(index)
        await expect(link).to_be_focused()
        await expect(link).to_have_accessible_name(re.compile(r"\S"))
        await fit(link)
        row["records"] += 1
    for index in reversed(range(len(actual) - 1)):
        await page.keyboard.press("Shift+Tab")
        await expect(links.nth(index)).to_be_focused()
        await fit(links.nth(index))
    target = links.nth(actual.index(base + chosen))
    title = (await target.locator("bdi").inner_text()).strip()
    assert title
    detail = await follow(page, target, base + chosen, phone, row)
    await verify_detail(page, detail, title, row)
    return title


async def verify_detail(page, detail, title, row):
    # Wait for the detail component, not just the URL of a streaming page.
    if PRODUCT == "jaryan":
        form = detail.locator('form:has(input[name="contact_email"]:visible)')
        await expect(form.locator('input[name="contact_email"]')).to_be_editable()
        await expect(form.locator('input[name="title"]')).to_have_value(title)
    elif PRODUCT == "masir":
        await expect(detail.locator('select[name="progress"]:visible')).to_have_value("40")
        await expect(detail.locator("h1:visible")).to_have_text(title)
    else:
        cancelled = "لغو شد و فرستاده نشد" if row["locale"] == "fa" else "Cancelled, not sent"
        await expect(detail.get_by_text(cancelled, exact=True)).to_be_visible()
        await expect(detail.locator("h1:visible")).to_have_text(title)
    await layout(page)


async def history_return(page, base, chosen, title, phone, row):
    """Use both real history entries created by opening a record then choosing the list."""
    trigger = page.locator(".workspace-header :is(.rcp-field,.rcp-compact):visible")
    field = page.locator(".rcp-input:visible")
    for move, path in ((page.go_back, chosen), (page.go_forward, ENTRY)):
        await expect(trigger).to_be_enabled()
        if phone:
            await trigger.tap()
        else:
            await page.keyboard.press("Control+k")
        await expect(field).to_be_focused()
        await expect(field).to_have_value("")
        await field.fill("Unlisted section 8435")
        await expect(page.locator(".rcp-empty:visible")).to_be_visible()
        await move()
        main = await ready(page, base + path, row["locale"])
        await expect(field).to_be_hidden()
        if path == chosen:
            await verify_detail(page, main, title, row)
        else:
            await expect(main.locator('figure[data-size="panel"]:visible .iso-scene[data-live]')).to_be_visible()
    await use(page, trigger, phone)
    await expect(field).to_be_focused()
    await expect(field).to_have_value("")
    await page.keyboard.press("Escape")
    await expect(field).to_be_hidden()
    await expect(trigger).to_be_focused()
    row["history_return"] = True


async def pose(stage):
    state = await stage.evaluate("""root => {
        const pins = [...root.querySelectorAll('button.iso-pin')];
        const parts = [...root.querySelectorAll('.iso-piece,.iso-cube')];
        return {
          reduced: matchMedia('(prefers-reduced-motion: reduce)').matches,
          transforms: parts.map(el => el.getAttribute('transform')),
          pins: pins.map(el => [el.style.left, el.style.top]),
          moving: root.getAnimations({subtree:true}).some(a => a.playState === 'running' &&
            a.effect?.getKeyframes().some(k => 'transform' in k || 'translate' in k)),
        };
    }""")
    assert state["reduced"] and not state["moving"] and state["transforms"]
    assert len(state["pins"]) == 4 and all(x.endswith("%") for xy in state["pins"] for x in xy)
    return state


async def figure(page, main, base, phone, row):
    panel = main.locator('figure[data-size="panel"]:visible')
    stage = panel.locator(".iso-stage")
    await stage.scroll_into_view_if_needed()
    pins, links = panel.locator("button.iso-pin"), panel.locator(".iso-routes a[href]")
    await expect(pins).to_have_count(4)
    await expect(links).to_have_count(4)
    assert await links.evaluate_all("items => items.map(el => el.href)") == [base + route for route in TARGETS]
    forward, back = ("ArrowRight", "ArrowLeft") if row["locale"] == "en" else ("ArrowLeft", "ArrowRight")
    await tab_to(page, pins.first)
    await page.keyboard.press(back)
    await expect(pins.last).to_be_focused()
    await page.keyboard.press(forward)
    await expect(pins.first).to_be_focused()
    await layout(page)
    still = await pose(stage)
    # The first button starts selected. Visit it last to require a real state change.
    for index in (1, 2, 3, 0):
        pin = pins.nth(index)
        caption = links.nth(index)
        label = (await caption.inner_text()).strip()
        assert label
        await expect(pin).to_have_accessible_name(label)
        await expect(caption).to_have_accessible_name(label)
        box = await pin.bounding_box()
        assert box and min(box["width"], box["height"]) >= 43.9
        await expect(pin).to_have_attribute("aria-pressed", "false")
        if phone:
            await pin.tap()
        else:
            await page.keyboard.press(forward)
            await expect(pin).to_be_focused()
            await fit(pin)
            await page.keyboard.press("Enter")
        await expect(pin).to_have_attribute("aria-pressed", "true")
        await expect(stage.locator('button[aria-pressed="true"]')).to_have_count(1)
        await expect(panel.locator('.iso-routes li[data-active="true"] a')).to_have_accessible_name(label)
        await layout(page)
        assert await pose(stage) == still
        row["markers"] += 1


async def captions(page, main, base, phone, row, paths):
    for index, route in enumerate(TARGETS):
        if index:
            main = await load_list(page, base + LIST, row["locale"])
        panel = main.locator('figure[data-size="panel"]:visible')
        stage = panel.locator(".iso-stage")
        await stage.evaluate("el => { el.hidden = true }")
        await expect(stage).to_be_hidden()
        link = panel.locator(".iso-routes a[href]").nth(index)
        assert await link.evaluate("el => el.href") == base + route
        await expect(link).to_be_visible()
        prior_heading = await main.locator("h1:visible").inner_text()
        new = await follow(page, link, base + route, phone, row)
        if route.partition("?")[0] == ENTRY:
            # The tracker tabs and library views share a route and can share a heading.
            active = new.locator('nav a[aria-current="page"]:visible')
            await expect(active).to_have_attribute("href", urlsplit(base).path + route)
            await expect(active).to_have_count(1)
            assert await active.evaluate("el => el.href") == base + route
        else:
            heading = new.locator("h1:visible")
            await expect(heading).not_to_have_text(prior_heading, use_inner_text=True)
            await expect(heading).to_have_text(re.compile(r"\S"))
        await layout(page)
        if PRODUCT == "jooya" and route == "/approvals":
            inbox = new.locator('li a[href*="/approvals/"]:visible').filter(has=page.locator("bdi"))
            await expect(inbox).to_have_count(1)
            assert await inbox.evaluate("el => el.href") == base + paths[2]
            await expect(inbox).to_have_accessible_name(re.compile(r"\S"))
            title = (await inbox.locator("bdi").inner_text()).strip()
            assert title
            detail = await follow(page, inbox, base + paths[2], phone, row)
            await expect(detail.locator("h1:visible")).to_have_text(title)
            row["records"] += 1
        row["text_destinations"] += 1


async def exercise_view(page, web, phone, paths, row):
    prefix = "/en" if row["locale"] == "en" else ""
    base = web + prefix
    save(row, "list")
    main = await load_list(page, base + LIST, row["locale"])
    save(row, "menus")
    await header_menus(page, web, phone, row)
    save(row, "rail")
    label = await rail(page, web, prefix, phone, row)
    assert row["menus"] == 4
    save(row, "command")
    await command(page, label, phone)
    assert page.url == base + LIST
    row["command_focus"] = True
    save(row, "records")
    title = await records_and_detail(page, main, base, paths, phone, row)
    save(row, "search-return")
    await return_via_search(page, base, label, phone, row)
    save(row, "history-return")
    await history_return(page, base, paths[1], title, phone, row)
    save(row, "diagram")
    main = await load_list(page, base + LIST, row["locale"])
    await figure(page, main, base, phone, row)
    save(row, "text")
    await captions(page, main, base, phone, row, paths)
    assert row["markers"] == row["text_destinations"] == 4


async def check_workspace(page, web, db, records, first_locale):
    """Reuse the authenticated app and the existing browser request policy."""
    width = page.viewport_size["width"]
    assert width in (375, 1440) and first_locale in ("en", "fa")
    stage = f"workspace-{width}"
    before = await snapshot(db)
    paths = record_paths(before, records)
    writes = 0

    async def only_reads(route):
        nonlocal writes
        if route.request.method not in ("GET", "HEAD"):
            writes += 1
            await route.abort()
        else:
            # The context still applies the career launcher's loopback filter.
            await route.fallback()

    await page.route("**/*", only_reads)
    try:
        for locale in (first_locale, "fa" if first_locale == "en" else "en"):
            mark(stage, locale=locale)
            row = {"locale": locale, "width": width, "passed": False, "menus": 0, "rail_links": 0,
                   "records": 0, "markers": 0, "text_destinations": 0}
            try:
                await exercise_view(page, web, width == 375, paths, row)
                save(row, "unchanged")
                assert not writes and await snapshot(db) == before
                row["passed"] = True
                row["step"] = "complete"
            except Exception:
                if not page.is_closed():
                    row["overflow"] = await page.evaluate("""() => {
                        const extra = document.documentElement.scrollWidth - innerWidth;
                        if (extra <= 1) return null;
                        const outside = Array.from(document.querySelectorAll('main *')).map(n => {
                            const r = n.getBoundingClientRect();
                            return [n.tagName, Math.round(r.x), Math.round(r.width),
                              (n.getAttribute('class') || '').split(' ').filter(
                                t => /^[a-z-]{1,28}$/.test(t)
                              ).slice(0, 4)];
                        }).filter(([, x, w]) => w && (x < -1 || x + w > innerWidth + 1));
                        return {extra, boxes: outside.slice(0,10)};
                    }""")
                raise
            finally:
                row["blocked_writes"] = writes
                save(row, row["step"])
            mark("unchanged", locale=locale, passed=stage)
    finally:
        await page.unroute("**/*", only_reads)

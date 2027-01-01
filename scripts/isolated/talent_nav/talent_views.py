"""Signed-in views with real keyboard events, touch input and product navigation."""

import re
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from playwright.async_api import async_playwright, expect

import receipt

TEXT = re.compile(r"\S")
PANEL = 'figure[data-size="panel"]:visible'
COMMAND = ".workspace-header :is(.rcp-field,.rcp-compact):visible"
MENUS = 'header.workspace-header:visible button[aria-haspopup="menu"]:visible'


async def settle(page):
    await page.evaluate("""async () => {
        await document.fonts.ready;
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
    }""")
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


async def fit(locator):
    # Check the painted, focused link after native scrolling, including inside a drawer.
    assert await locator.evaluate("""node => {
        const rects = [...node.getClientRects()].filter(r => r.width > 1 && r.height > 1);
        return rects.length > 0 && (!node.clientWidth || node.scrollWidth <= node.clientWidth + 2)
          && rects.every(r => r.left >= -1 && r.right <= innerWidth + 1
            && node.contains(document.elementFromPoint(r.left + r.width/2, r.top + r.height/2)));
    }""")


async def tab_to(page, target, *, reverse=False):
    await expect(target).to_be_visible()
    for _ in range(75):
        if await target.evaluate("el => document.activeElement === el"):
            await fit(target)
            return
        await page.keyboard.press("Shift+Tab" if reverse else "Tab")
    raise AssertionError("unreachable-control")


async def activate(page, control, phone):
    if phone:
        await control.tap()
    else:
        await tab_to(page, control)
        await page.keyboard.press("Enter")


async def traverse(page, links, phone):
    size = await links.count()
    assert size > 0
    await tab_to(page, links.first)
    for index in range(size):
        if index:
            await page.keyboard.press("Tab")
        item = links.nth(index)
        await expect(item).to_be_focused()
        await expect(item).to_have_accessible_name(TEXT)
        await fit(item)
        if phone:
            await item.tap(trial=True)
    for index in reversed(range(size - 1)):
        await page.keyboard.press("Shift+Tab")
        await expect(links.nth(index)).to_be_focused()
        await fit(links.nth(index))
    return size


async def ready(page, url, locale):
    await expect(page).to_have_url(url, timeout=18_000)
    await expect(page.locator("html")).to_have_attribute("lang", locale)
    await expect(page.locator("html")).to_have_attribute("dir", "rtl" if locale == "fa" else "ltr")
    main = page.locator("main:visible")
    await expect(main).to_have_count(1)
    header = main.locator("h1:visible")
    await expect(header).to_have_count(1, timeout=15_000)
    await expect(header).to_have_text(TEXT)
    await settle(page)
    return main


async def menu_checks(page, web, entry, phone, view):
    triggers = page.locator(MENUS)
    await expect(triggers).to_have_count(4)
    alternate = []
    for index, trigger in enumerate(await triggers.all()):
        await expect(trigger).to_have_accessible_name(TEXT)
        await activate(page, trigger, phone)
        panel = page.locator('[role="menu"]:visible')
        await expect(panel).to_have_count(1)
        await settle(page)
        if await panel.locator("a[hreflang]").count():
            alternate.append(index)
            for lang in ("en", "fa"):
                target = panel.locator(f'a[hreflang="{lang}"]')
                href = await target.get_attribute("href")
                assert href and urljoin(page.url, href) == web + ("/en" if lang == "en" else "") + entry
        enabled = panel.locator('[role^="menuitem"]:visible:not([aria-disabled="true"])')
        assert await enabled.count()
        for key, option in (("End", enabled.last), ("Home", enabled.first)):
            await page.keyboard.press(key)
            await expect(option).to_be_focused()
            await fit(option)
        await page.keyboard.press("Escape")
        await expect(panel).to_be_hidden()
        await expect(trigger).to_be_focused()
        await fit(trigger)
        view["menus"] += 1
    language_index, = alternate
    return language_index


async def navigation(page, phone, product, path, locale):
    if phone:
        opener = page.locator('.workspace-brand button[aria-haspopup="dialog"]:visible')
        await opener.tap()
        container = page.locator('[role="dialog"]:visible').filter(has=page.locator(".workspace-nav"))
        await expect(container).to_be_visible()
    else:
        container = page.locator("#workspace-rail:visible")
    nav = container.locator(".workspace-nav")
    field = nav.locator('input[type="search"]')
    await expect(field).to_have_accessible_name("جست‌وجو در منو" if locale == "fa" else "Search navigation")
    if phone:
        await field.tap()
    else:
        await tab_to(page, field)
    links = nav.locator("ul a[href]:visible")
    active = nav.locator(f'ul a[aria-current="page"][href="{path}"]')
    await expect(active).to_have_count(1)
    label = (await active.locator("span.truncate").inner_text()).strip()
    count = await traverse(page, links, phone)
    assert label and count >= receipt.MIN_RAIL[product]
    await tab_to(page, field, reverse=True)
    await field.fill(label)
    await expect(links).not_to_have_count(count)
    await expect(active).to_be_visible()
    await field.fill("Unlisted section 8435")
    await expect(links).to_have_count(0)
    await expect(nav.get_by_role("status")).to_be_visible()
    await page.keyboard.press("Escape")
    await expect(field).to_have_value("")
    await expect(field).to_be_focused()
    await expect(links).to_have_count(count)
    if phone:
        await page.keyboard.press("Escape")
        await expect(container).to_be_hidden()
        await expect(opener).to_be_focused()
    return label, count


async def command(page, phone):
    trigger = page.locator(COMMAND)
    if phone:
        await trigger.tap()
    else:
        await tab_to(page, trigger, reverse=True)
        await page.keyboard.press("Enter")
    field = page.locator(".rcp-input:visible")
    clear = page.locator(".rcp-clear:visible")
    dismiss = page.locator(".rcp-dismiss:visible")
    await expect(field).to_be_focused()
    await field.fill("Unlisted section 8435")
    empty = page.locator(".rcp-empty:visible")
    await expect(empty).to_be_visible()
    if phone:
        await empty.tap()
    else:
        await empty.click()
    await expect(field).to_be_focused()
    for key, target in (("Tab", clear), ("Tab", dismiss), ("Shift+Tab", clear)):
        await page.keyboard.press(key)
        await expect(target).to_be_focused()
        await fit(target)
    await activate(page, clear, phone)
    await expect(field).to_be_focused()
    await expect(field).to_have_value("")
    for target in (dismiss, field):
        await page.keyboard.press("Tab")
        await expect(target).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(field).to_be_hidden()
    await expect(trigger).to_be_focused()
    await fit(trigger)
    # Browser default focus handling runs after mousedown, even on the backdrop.
    scrim = page.locator(".rcp-scrim:visible")
    await activate(page, trigger, phone)
    await expect(field).to_be_focused()
    if phone:
        await scrim.tap(position={"x": 6, "y": 6})
    else:
        await scrim.click(position={"x": 6, "y": 6})
    await expect(field).to_be_hidden()
    await expect(trigger).to_be_focused()


async def return_to_list(page, label, phone):
    await expect(page.locator(COMMAND)).to_be_enabled()
    if phone:
        await page.locator(COMMAND).tap()
    else:
        await page.keyboard.press("Control+k")
    field = page.locator(".rcp-input:visible")
    await expect(field).to_be_focused()
    await field.fill(label)
    text = page.locator(".rcp-text").filter(has_text=re.compile("^" + re.escape(label) + "$"))
    option = page.locator('.rcp-option[data-kind="link"]').filter(has=text)
    await expect(option).to_have_count(1)
    if phone:
        await option.tap()
    else:
        # Trigger only a matching navigation result. Never select an assistant workflow.
        for _ in range(await page.locator(".rcp-option").count()):
            if await option.get_attribute("aria-selected") == "true":
                break
            await page.keyboard.press("ArrowDown")
        await expect(option).to_have_attribute("aria-selected", "true")
        identifier = await option.get_attribute("id")
        assert identifier
        await expect(field).to_have_attribute("aria-activedescendant", identifier)
        await expect(field).to_be_focused()
        await page.keyboard.press("Enter")
    await expect(field).to_be_hidden()


def record_links(main, path):
    # Separ's advice cards point to the same case, even with an empty filtered list.
    # Only the directory rows are filtered. The résumé illustration also links to /new.
    return main.locator(f'ul:not(.iso-routes) > li:not([data-step]) a[href^="{path}/"]:not([href$="/new"]):visible')


async def check_records(main, path, records):
    links = record_links(main, path)
    await expect(links).to_have_count(len(records))
    actual = await links.evaluate_all("links => links.map(el => el.getAttribute('href'))")
    assert set(actual) == {path + "/" + key for key in records}
    for key, title in records.items():
        link = links.and_(main.locator(f'a[href="{path}/{key}"]'))
        await expect(link).to_contain_text(title, use_inner_text=True)
    return links


async def separ_return(page, main, base, path, records, view):
    # The list was cleared before opening the detail. With cached Next routes a
    # hidden filter is reactivated on return. Observe both the 350 ms debounce
    # and a possible corrective debounce without delaying either interaction.
    summary = await page.evaluate("""async ({path, expected}) => {
        const out = {samples: 0, stale_query: 0, stale_field: 0, missing: 0, wrong_target: 0};
        const until = performance.now() + 850;
        do {
            const field = [...document.querySelectorAll('main [role=search] input[type=search]')]
              .find(node => node.getClientRects().length);
            const links = [...document.querySelectorAll("main ul:not(.iso-routes) > li:not([data-step]) a[href]")]
              .filter(node => node.pathname.startsWith(path + "/") && node.getClientRects().length);
            out.samples++;
            if (new URL(location.href).searchParams.has("q")) out.stale_query++;
            if (field?.value) out.stale_field++;
            if (links.length !== expected.length) out.missing++;
            if (links.some(link => !expected.includes(link.getAttribute("href")))) out.wrong_target++;
            await new Promise(requestAnimationFrame);
        } while (performance.now() < until);
        return out;
    }""", {"path": path, "expected": [path + "/" + key for key in records]})
    view["return_state"] = summary
    await expect(page).to_have_url(base)
    await expect(main.locator('[role="search"] input[type="search"]:visible')).to_have_value("")
    await check_records(main, path, records)
    assert summary["samples"] > 1
    assert not view["restored_query"]
    assert not any(summary[key] for key in ("stale_query", "stale_field", "missing", "wrong_target"))


async def filter_list(page, main, path, product, records, phone, locale):
    # Tajrobe has a second cross-page finder. Scope to the on-page question list.
    if product == "tajrobe":
        search = main.locator("section[aria-label]:visible").filter(
            has=page.get_by_role("searchbox", name="متن سؤال یا نام" if locale == "fa" else "Question or name")
        )
        reset = search.get_by_role("button", name="پاک کردن فیلترها" if locale == "fa" else "Reset filters")
    else:
        search = main.locator('[role="search"]:visible')
        reset = search.get_by_role("button")
    field = search.locator('input[type="search"]:visible')
    await expect(field).to_have_accessible_name(TEXT)
    if phone:
        await field.tap()
    else:
        await tab_to(page, field)
    needle = "پروژه" if locale == "fa" else "bridge"
    selected, = [key for key, title in records.items() if needle in title.lower()]
    await field.fill(needle)
    await check_records(main, path, {selected: records[selected]})
    await field.fill("Ultramarine8847")
    await expect(record_links(main, path)).to_have_count(0)
    await expect(reset).to_be_enabled()
    await activate(page, reset, phone)
    await expect(field).to_have_value("")
    await check_records(main, path, records)
    await settle(page)
    return selected


async def open_record(page, main, base, product, chosen, records, phone, view):
    path = urlsplit(base).path
    links = await check_records(main, path, records)
    view["records"] = await links.count()
    rows = main.locator("li:not([data-step]):visible").filter(
        has=page.locator(f'a[href^="{path}/"]:not([href$="/new"])')
    )
    await expect(rows).to_have_count(len(records))
    # Includes the résumé row's export, duplicate and remove controls. Never invoke the latter two.
    actions = rows.locator('a[href]:visible,button:enabled:visible')
    view["record_controls"] = await traverse(page, actions, phone)
    target = links.and_(main.locator(f'a[href="{path}/{chosen}"]'))
    await activate(page, target, phone)
    detail = await ready(page, base + "/" + chosen, view["locale"])
    await verify_detail(page, detail, product, chosen, records)


async def verify_detail(page, detail, product, chosen, records):
    if product == "tajrobe":
        # Cached lists can retain the same question in a hidden link during a Next transition.
        question = detail.locator('p[dir="auto"]:visible').filter(
            has_text=re.compile("^" + re.escape(records[chosen]) + "$")
        )
        await expect(question).to_have_count(1, timeout=15_000)
        await expect(question).to_have_text(records[chosen], use_inner_text=True)
    else:
        await expect(detail.locator("h1:visible")).to_have_text(records[chosen], use_inner_text=True)
    await settle(page)


async def history_return(page, base, product, chosen, records, phone, view):
    """Use the real history entries, including the list restored from the command palette."""
    trigger = page.locator(COMMAND)
    field = page.locator(".rcp-input:visible")
    for move, url in ((page.go_back, base + "/" + chosen), (page.go_forward, base)):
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
        main = await ready(page, url, view["locale"])
        await expect(field).to_be_hidden()
        if url == base:
            await check_records(main, urlsplit(base).path, records)
            await expect(main.locator(PANEL + " .iso-scene[data-live]")).to_be_visible()
        else:
            await verify_detail(page, main, product, chosen, records)
    await activate(page, trigger, phone)
    await expect(field).to_be_focused()
    await expect(field).to_have_value("")
    await page.keyboard.press("Escape")
    await expect(field).to_be_hidden()
    await expect(trigger).to_be_focused()
    view["history_return"] = True
    return main


async def pose(stage):
    state = await stage.evaluate("""node => ({
        reduced: matchMedia('(prefers-reduced-motion: reduce)').matches,
        parts: [...node.querySelectorAll('.iso-piece,.iso-cube')].map(el => el.getAttribute('transform')),
        pins: [...node.querySelectorAll('.iso-pin')].map(el => [el.style.left, el.style.top]),
        moving: node.getAnimations({subtree:true}).some(a => a.playState === 'running'
          && a.effect?.getKeyframes().some(k => 'transform' in k || 'translate' in k))
    })""")
    assert state["reduced"] and not state["moving"] and state["parts"]
    assert len(state["pins"]) == 3 and all(v.endswith("%") for xy in state["pins"] for v in xy)
    return state


async def markers(page, panel, destinations, phone, view):
    stage = panel.locator(".iso-stage")
    await expect(stage.locator(".iso-scene[data-live]")).to_be_visible()
    pins = stage.locator("button.iso-pin")
    captions = panel.locator(".iso-routes a[href]")
    await expect(pins).to_have_count(3)
    await expect(captions).to_have_count(3)
    assert await captions.evaluate_all("items => items.map(el => el.href)") == destinations
    next_key, previous = ("ArrowRight", "ArrowLeft") if view["locale"] == "en" else ("ArrowLeft", "ArrowRight")
    await tab_to(page, pins.first)
    await page.keyboard.press(previous)
    await expect(pins.last).to_be_focused()
    await page.keyboard.press(next_key)
    await expect(pins.first).to_be_focused()
    await settle(page)
    prior = await pose(stage)
    names = []
    for index in range(3):
        name = (await captions.nth(index).inner_text()).strip()
        assert name and name not in names
        names.append(name)
        await expect(captions.nth(index)).to_have_accessible_name(name)
        await expect(pins.nth(index)).to_have_accessible_name(name)
    # A genuine change of selected item for every button, including the initial one.
    for index in (1, 2, 0):
        pin = pins.nth(index)
        box = await pin.bounding_box()
        assert box and min(box["height"], box["width"]) >= 43.9
        await expect(pin).to_have_attribute("aria-pressed", "false")
        if phone:
            await pin.tap()
        else:
            await page.keyboard.press(next_key)
            await expect(pin).to_be_focused()
            await fit(pin)
            await page.keyboard.press("Enter")
        await expect(pin).to_have_attribute("aria-pressed", "true")
        await expect(stage.locator('[aria-pressed="true"]')).to_have_count(1)
        await expect(panel.locator('.iso-routes li[data-active="true"] a')).to_have_accessible_name(names[index])
        await settle(page)
        assert await pose(stage) == prior
        view["markers"] += 1
    return names


async def load(page, base, locale):
    response = await page.goto(base, wait_until="domcontentloaded")
    assert response and response.status == 200
    main = await ready(page, base, locale)
    await expect(main.locator(PANEL + " .iso-scene[data-live]")).to_be_visible()
    return main


async def captions(page, main, base, destinations, names, phone, view):
    for index, destination in enumerate(destinations):
        if index:
            main = await load(page, base, view["locale"])
        panel = main.locator(PANEL)
        stage = panel.locator(".iso-stage")
        # Remove only the graphic. Re-use the application's own visible text links.
        await stage.evaluate("el => { el.hidden = true }")
        await expect(stage).to_be_hidden()
        target = panel.locator(".iso-routes a[href]").nth(index)
        await expect(target).to_be_visible()
        await expect(target).to_have_accessible_name(names[index])
        assert await target.evaluate("el => el.href") == destination
        before = await main.locator("h1:visible").inner_text()
        if destination == base:
            await target.evaluate("""el => {
                window.__navLocalClick = false;
                el.addEventListener("click", ev => {window.__navLocalClick = ev.isTrusted}, {once:true});
            }""")
        await activate(page, target, phone)
        new = await ready(page, destination, view["locale"])
        heading = new.locator("h1:visible")
        if destination == base:
            assert await page.evaluate("window.__navLocalClick === true")
            await expect(heading).to_have_text(before, use_inner_text=True)
            view["current_links"] += 1
        else:
            await expect(heading).not_to_have_text(before, use_inner_text=True)
            await expect(heading).to_have_text(TEXT)
            view["destinations"] += 1
        await settle(page)


async def visit(page, product, web, records, unchanged, view):
    lang = view["locale"]
    phone = view["width"] == 375
    prefix = "/en" if lang == "en" else ""
    entry = receipt.LIST[product]
    path = prefix + entry
    base = web + path
    destinations = [web + prefix + route for route in receipt.ROUTES[product]]

    def step(name):
        # A failed step is never added to the completed list.
        if "step" in view:
            view["verified"].append(view["step"])
        view["step"] = name
        receipt.checkpoint(product, view, name)

    step("list")
    main = await ready(page, base, lang)
    await expect(main.locator(PANEL + " .iso-scene[data-live]")).to_be_visible()
    await check_records(main, path, records)
    step("menus")
    language_index = await menu_checks(page, web, entry, phone, view)
    step("navigation")
    label, view["rail"] = await navigation(page, phone, product, path, lang)
    step("command")
    await command(page, phone)
    assert page.url == base
    view["command_focus"] = True
    step("filter")
    chosen = await filter_list(page, main, path, product, records, phone, lang)
    await expect(page).to_have_url(base)
    step("records")
    await open_record(page, main, base, product, chosen, records, phone, view)
    step("detail")
    await expect(page).to_have_url(base + "/" + chosen)
    await expect(page.locator(COMMAND)).to_be_enabled()
    step("return")
    if product == "separ":
        view["restored_query"] = 0

        def observe_return(frame):
            if frame == page.main_frame:
                location = urlsplit(frame.url)
                if location.path == path and "q" in parse_qs(location.query):
                    view["restored_query"] += 1

        page.on("framenavigated", observe_return)
        try:
            await return_to_list(page, label, phone)
            main = await ready(page, base, lang)
            await separ_return(page, main, base, path, records, view)
        finally:
            page.remove_listener("framenavigated", observe_return)
    else:
        await return_to_list(page, label, phone)
        main = await ready(page, base, lang)
        await check_records(main, path, records)
    main = await history_return(page, base, product, chosen, records, phone, view)
    step("markers")
    names = await markers(page, main.locator(PANEL), destinations, phone, view)
    step("captions")
    await captions(page, main, base, destinations, names, phone, view)
    step("unchanged")
    await unchanged()
    assert view["blocked"] == view["page_errors"] == 0 and "http_error" not in view
    step("complete")
    return language_index


async def switch(page, web, entry, locale, phone, language_index):
    # The next view must result from the actual language menu, never a second login or goto.
    await load(page, web + ("" if locale == "en" else "/en") + entry,
               "fa" if locale == "en" else "en")
    await activate(page, page.locator(MENUS).nth(language_index), phone)
    menu = page.locator('[role="menu"]:visible')
    other = menu.locator(f'a[hreflang="{locale}"]')
    await expect(other).to_be_enabled()
    href = await other.get_attribute("href")
    expected = web + ("/en" if locale == "en" else "") + entry
    assert href and urljoin(page.url, href) == expected
    if phone:
        await other.tap()
    else:
        await page.keyboard.press("Home")
        await expect(other).to_be_focused()
        await page.keyboard.press("Enter")
    await expect(page).to_have_url(expected, timeout=18_000)


async def diagnostic_counts(page, path, records):
    """Return counts only. Never include a URL, a title or a text snippet."""
    main = page.locator("main:visible")
    return {
        "mains": await main.count(),
        "headings": await main.locator("h1:visible").count(),
        "directory_links": await record_links(main, path).count(),
        "list_path": int(urlsplit(page.url).path == path),
        "query_present": int("q" in parse_qs(urlsplit(page.url).query)),
        "nonempty_filters": await main.locator('[role="search"] input[type="search"]:visible').evaluate_all(
            "fields => fields.filter(field => field.value).length",
        ),
        "all_row_links": await main.locator('ul:not(.iso-routes) > li:not([data-step]) a[href]').count(),
        "visible_row_links": await main.locator('ul:not(.iso-routes) > li:not([data-step]) a[href]:visible').count(),
        "advice_links": await main.locator(f'li[data-step] a[href^="{path}/"]:visible').count(),
        "alerts": await main.locator('[role="alert"]:visible').count(),
        "matching_text": sum([await main.get_by_text(text, exact=True).count() for text in records.values()]),
        "visible_paragraphs": await main.locator('p[dir="auto"]:visible').count(),
        "visible_matches": await main.locator('p[dir="auto"]:visible').evaluate_all(
            "(nodes, titles) => nodes.filter(p => titles.includes(p.innerText.trim())).length",
            list(records.values()),
        ),
    }


async def device(browser, product, issuer, web, owner, records, unchanged, width):
    phone = width == 375
    order = ("fa", "en") if phone else ("en", "fa")
    context = await browser.new_context(
        viewport={"width": width, "height": 900}, has_touch=phone, color_scheme="dark",
        locale="fa-IR" if phone else "en-GB", timezone_id="UTC", reduced_motion="reduce",
        service_workers="block", accept_downloads=False,
    )
    entry = receipt.LIST[product]
    targets = {entry, *receipt.ROUTES[product], *(entry + "/" + key for key in records)}
    counters = {"blocked": 0, "page_errors": 0}
    callbacks = 0

    async def restrict(route):
        request = route.request
        url = urlsplit(request.url)
        if request.method not in ("GET", "HEAD") or f"{url.scheme}://{url.netloc}" not in {issuer, web}:
            counters["blocked"] += 1
            await route.abort()
        else:
            await route.continue_()

    def observe(response):
        nonlocal callbacks
        url = urlsplit(response.url)
        if f"{url.scheme}://{url.netloc}" != web:
            return
        if url.path == "/api/auth/callback" and response.request.resource_type == "document":
            callbacks += 1
        if (response.request.resource_type in {"document", "fetch"}
                and url.path.removeprefix("/en") in targets and response.status >= 400):
            counters["http_error"] = response.status

    def page_error(_):
        counters["page_errors"] += 1

    try:
        await context.route("**/*", restrict)
        await context.add_cookies([
            {"name": key, "value": value, "url": issuer}
            for key, value in owner.browser.cookies.items()
        ])
        page = await context.new_page()
        page.set_default_timeout(15_000)
        page.on("pageerror", page_error)
        page.on("response", observe)
        for index, locale in enumerate(order):
            view = {
                "key": f"{locale}-{width}", "locale": locale, "width": width, "verified": [],
                "menus": 0, "markers": 0, "destinations": 0, "current_links": 0, **counters,
            }
            try:
                if index == 0:
                    receipt.update(product, "login")
                    first = ("/en" if locale == "en" else "") + entry
                    login = web + "/api/auth/login?" + urlencode({"returnTo": first})
                    response = await page.goto(login, wait_until="domcontentloaded")
                    assert response and response.status == 200 and callbacks == 1
                else:
                    receipt.checkpoint(product, view, "switch")
                    await switch(page, web, entry, locale, phone, language_index)
                language_index = await visit(page, product, web, records, unchanged, view)
                assert callbacks == 1 and len(context.pages) == 1
                assert not any(counters.values())
            except Exception:
                try:
                    path = ("/en" if locale == "en" else "") + entry
                    view["counts"] = await diagnostic_counts(page, path, records)
                except Exception:
                    view["counts_unavailable"] = True
                raise
            finally:
                view.update(counters)
                receipt.checkpoint(product, view, view.get("step", "switch" if index else "list"))
    finally:
        await context.close()


async def inspect_pages(product, issuer, web, owner, records, unchanged):
    switches = 0
    async with async_playwright() as driver:
        browser = await driver.chromium.launch(executable_path="/usr/bin/chromium", headless=True)
        try:
            for width in (1440, 375):
                await device(browser, product, issuer, web, owner, records, unchanged, width)
                switches += 1
        finally:
            await browser.close()
    return switches

"""Signed-in views with real keyboard events, touch input and product navigation."""

import re
from urllib.parse import urlencode, urljoin, urlsplit

from playwright.async_api import async_playwright, expect

import receipt

TEXT = re.compile(r"\S")
BAR = ":is(header.workspace-top,header.workspace-bar):visible"
COMMAND = BAR + " :is(.rcp-field,.rcp-compact):visible"
MENUS = BAR + ' button[aria-haspopup="menu"]:visible'
CHAPTERS = ("referable-jobs", "review-queue", "reward-triage")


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
    await expect(triggers).to_have_count(3)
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
        opener = page.locator(BAR + ' button[aria-haspopup="dialog"]:visible').first
        await opener.tap()
        container = page.locator('[role="dialog"]:visible').filter(has=page.locator("nav .workspace-nav-search"))
        await expect(container).to_be_visible()
    else:
        container = page.locator("aside:visible").filter(has=page.locator(".workspace-nav-search"))
    nav = container.locator("nav:visible")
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
    referral = ""
    if product == "moaref":
        target = ("/en" if locale == "en" else "") + "/referrals"
        referral = (await nav.locator(f'ul a[href="{target}"] span.truncate').inner_text()).strip()
        assert referral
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
    return label, count, referral


async def command(page, phone, label):
    trigger = page.locator(COMMAND)
    if phone:
        await trigger.tap()
    else:
        await tab_to(page, trigger, reverse=True)
        await page.keyboard.press("Enter")
    field = page.locator(".rcp-input:visible")
    dismiss = page.locator(".rcp-dismiss:visible")
    await expect(field).to_be_focused()
    await field.fill("Unlisted section 8435")
    await expect(page.locator(".rcp-empty:visible")).to_be_visible()
    await field.fill(label)
    option = page.locator('.rcp-option[data-kind="link"]').filter(
        has=page.locator(".rcp-text").filter(has_text=re.compile("^" + re.escape(label) + "$")),
    )
    await expect(option).to_be_visible()
    for target in (dismiss, field):
        await page.keyboard.press("Tab")
        await expect(target).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(field).to_be_hidden()
    await expect(trigger).to_be_focused()
    await fit(trigger)


async def use_link(page, label, phone):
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
    return main.locator(f'table:visible tbody tr a[href^="{path}/"]:visible')


async def check_records(main, path, records):
    links = record_links(main, path)
    await expect(links).to_have_count(len(records), timeout=15_000)
    for key, title in records.items():
        row = main.locator(f'table:visible tbody tr a[href="{path}/{key}"]:visible')
        await expect(row).to_have_accessible_name(title)
        await expect(row).to_have_text(title, use_inner_text=True)


async def filter_list(page, main, base, product, records, phone, view):
    # The browser location includes the origin. Only the row hrefs are relative.
    assert urlsplit(base).netloc and base == page.url
    path = urlsplit(base).path
    field = main.locator('[role="search"] input[type="search"]:visible')
    await expect(field).to_have_accessible_name(TEXT)
    if phone:
        await field.tap()
    else:
        await tab_to(page, field)
    needle = "Bridge"
    if view["locale"] == "fa":
        needle = "فروشگاه" if product == "fori" else "پژوهشگر"
        if product == "moaref":
            # Moaref intentionally accepts Persian and Finglish. بهار and the
            # start of Bridge share the same consonants, so both roles match.
            await field.fill("بهار")
            await expect(page).to_have_url(base + "?" + urlencode({"q": "بهار"}))
            await expect(main.locator("form[role=search]:visible")).to_have_attribute("aria-busy", "false")
            await expect(field).to_have_value("بهار")
            await check_records(main, path, records)
            view["cross_script_matches"] = len(records)
    picked, = (key for key, title in records.items() if needle in title)
    await field.fill(needle)
    await expect(page).to_have_url(base + "?" + urlencode({"q": needle}))
    await check_records(main, path, {picked: records[picked]})
    await expect(field).to_have_value(needle)
    missing = "Unlisted8435"
    await field.fill(missing)
    await expect(page).to_have_url(base + "?q=" + missing)
    await expect(field.locator('xpath=ancestor::*[@role="search"][1]')).to_have_attribute("aria-busy", "false")
    await expect(record_links(main, path)).to_have_count(0)
    if product == "moaref":
        await activate(page, main.locator("form[role=search] button.daily-reset"), phone)
    else:
        await field.fill("")
    await expect(page).to_have_url(base)
    await expect(field).to_have_value("")
    await check_records(main, path, records)
    return picked


async def open_record(page, main, base, product, chosen, records, phone, view):
    path = urlsplit(base).path
    table = main.locator("table[aria-label]:visible")
    rows = table.locator("tbody tr")
    heads = table.locator("thead th")
    await expect(table).to_have_accessible_name(TEXT)
    await expect(rows).to_have_count(2)
    view["records"] = await record_links(main, path).count()
    columns = 5 if product == "fori" else 7
    await expect(heads).to_have_count(columns)
    for row in await rows.all():
        labels = row.locator('[data-slot="mobile-label"]')
        await expect(labels).to_have_count(columns)
        if phone:
            for index, label in enumerate(await labels.all()):
                await expect(label).to_be_visible()
                heading = (await heads.nth(index).text_content()).strip()
                assert heading
                await expect(label).to_have_text(heading, use_inner_text=True)
                await expect(label).to_have_attribute("aria-hidden", "true")
                view["labels"] += 1
    controls = rows.locator('input[type="checkbox"]:visible,a[href]:visible')
    view["record_controls"] = await traverse(page, controls, phone)
    target = main.locator(f'table tbody tr a[href="{path}/{chosen}"]:visible')
    if product == "moaref":
        checkbox = rows.filter(has=page.locator(f'a[href="{path}/{chosen}"]')).locator('input[name="job_ids"]')
        await expect(checkbox).to_have_accessible_name(re.compile(re.escape(records[chosen])))
        if not phone:
            await tab_to(page, checkbox)
        for selected in (True, False):
            if phone:
                await checkbox.tap()
            else:
                await page.keyboard.press("Space")
            await expect(checkbox).to_be_checked(checked=selected)
    await activate(page, target, phone)


async def load(page, base, locale):
    response = await page.goto(base, wait_until="domcontentloaded")
    assert response and response.status == 200
    main = await ready(page, base, locale)
    await expect(page.locator(MENUS).first).to_be_enabled()
    return main


async def pose(stage):
    state = await stage.evaluate("""node => ({
        reduced: matchMedia('(prefers-reduced-motion: reduce)').matches,
        parts: [...node.querySelectorAll('.iso-piece,.iso-cube')].map(el => el.getAttribute('transform')),
        pins: [...node.querySelectorAll('button[data-pin]')].map(el => [el.style.left, el.style.top]),
        moving: node.getAnimations({subtree:true}).some(a => a.playState === 'running'
          && a.effect?.getKeyframes().some(k => 'transform' in k || 'translate' in k))
    })""")
    assert state["reduced"] and not state["moving"] and state["parts"]
    assert len(state["pins"]) == 3 and all(v.endswith("%") for xy in state["pins"] for v in xy)
    return state


async def arrow_wrap(page, controls, lang):
    await tab_to(page, controls.first)
    forward, back = ("ArrowRight", "ArrowLeft") if lang == "en" else ("ArrowLeft", "ArrowRight")
    for key, target in ((back, controls.last), (forward, controls.first)):
        await page.keyboard.press(key)
        await expect(target).to_be_focused()
        await fit(target)


async def stage_controls(page, stage, lang):
    await expect(stage.locator("svg.iso-scene[data-live]")).to_be_visible()
    pins = stage.locator("button[data-pin]")
    await expect(pins).to_have_count(3)
    await arrow_wrap(page, pins, lang)
    await settle(page)
    return pins, await pose(stage)


async def hit(page, controls, index, phone):
    item = controls.nth(index)
    await expect(item).to_have_attribute("data-pin", str(index))
    box = await item.bounding_box()
    assert box and min(box["height"], box["width"]) >= 43.9
    await activate(page, item, phone)
    return item


async def hide_stage(stage):
    # Simulate an unavailable drawing only after exercising the real illustration.
    # The text controls, descriptions, focus order and destinations stay product-owned.
    await stage.evaluate('stage => stage.style.setProperty("display", "none", "important")')
    await expect(stage).to_be_hidden()


async def fori_markers(page, dialog, phone, view):
    lang = view["locale"]
    stage = dialog.locator(".iso-stage")
    pins, initial = await stage_controls(page, stage, lang)
    choices = dialog.locator("button[aria-pressed]")
    await expect(choices).to_have_count(3)
    text = dialog.locator('p[aria-live="polite"]')
    description = await text.get_attribute("id")
    assert description
    steps = {}
    for i in (1, 2, 0):
        label = (await choices.nth(i).inner_text()).strip()
        assert label
        pin = await hit(page, pins, i, phone)
        await expect(pin).to_have_accessible_name(("Show " if lang == "en" else "نمایش ") + label)
        await expect(pin).to_have_attribute("title", label)
        await expect(pin).to_have_attribute("aria-controls", description)
        await expect(pin).to_have_attribute("aria-current", "step")
        await expect(dialog.locator('button[aria-current="step"]')).to_have_count(1)
        await expect(choices.nth(i)).to_have_attribute("aria-pressed", "true")
        await expect(text).to_have_text(TEXT)
        await settle(page)
        assert await pose(stage) == initial
        steps[i] = (label, (await text.inner_text()).strip())
        view["markers"] += 1
    assert len({s[0] for s in steps.values()}) == len({s[1] for s in steps.values()}) == 3
    return steps


async def fori_captions(page, dialog, steps, phone, view):
    await hide_stage(dialog.locator(".iso-stage"))
    choices = dialog.locator("button[aria-pressed]")
    text = dialog.locator('p[aria-live="polite"]')
    await arrow_wrap(page, choices, view["locale"])
    for i in (1, 2, 0):
        label, copy = steps[i]
        choice = choices.nth(i)
        await expect(choice).to_have_accessible_name(label)
        await expect(choice).to_have_attribute("aria-controls", await text.get_attribute("id"))
        await expect(choice).to_have_attribute("aria-pressed", "false")
        await activate(page, choice, phone)
        await expect(choice).to_have_attribute("aria-pressed", "true")
        await expect(dialog.locator('button[aria-pressed="true"]')).to_have_count(1)
        await expect(text).to_have_text(copy, use_inner_text=True)
        view["captions"] += 1


def guide_path(lang, index):
    return "/reference/index.html?" + urlencode({"lang": lang, "section": "handbook", "item": CHAPTERS[index]})


async def collection_target(intro, lang, index, label):
    current = intro.locator(".collection-guide")
    option = current.locator("button").nth(index)
    await expect(option).to_have_accessible_name(label)
    await expect(option).to_have_attribute("aria-pressed", "true")
    await expect(current.locator('button[aria-pressed="true"]')).to_have_count(1)
    link = current.locator("a")
    await expect(link).to_have_accessible_name(("Guide to " if lang == "en" else "راهنمای ") + label)
    await expect(link).to_have_attribute("href", guide_path(lang, index))
    return link


async def moaref_inline(page, intro, phone, view):
    lang = view["locale"]
    stage = intro.locator(".product-scene > .iso-stage:visible")
    pins, initial = await stage_controls(page, stage, lang)
    labels = []
    for i in range(3):
        pin = await hit(page, pins, i, phone)
        name = await pin.get_attribute("aria-label")
        assert name and name not in labels
        labels.append(name)
        await expect(pin).to_have_attribute("aria-pressed", "true")
        await collection_target(intro, lang, i, name)
        await settle(page)
        assert await pose(stage) == initial
        await pin.press("Escape")
        await expect(pin).to_have_attribute("aria-pressed", "false")
        view["inline"] += 1
    return labels


async def moaref_zoom(page, dialog, labels, phone, view):
    stage = dialog.locator(".iso-stage")
    pins, initial = await stage_controls(page, stage, view["locale"])
    descriptions = []
    for i, name in enumerate(labels):
        pin = await hit(page, pins, i, phone)
        await expect(pin).to_have_accessible_name(name)
        await expect(pin).to_have_attribute("aria-pressed", "true")
        await expect(dialog.locator('button[aria-pressed="true"]')).to_have_count(1)
        await expect(dialog.locator("footer strong")).to_have_text(name)
        description = (await dialog.locator("footer p").inner_text()).strip()
        assert description and description not in descriptions
        descriptions.append(description)
        await settle(page)
        assert await pose(stage) == initial
        view["markers"] += 1
    return descriptions


async def moaref_captions(page, web, path, labels, descriptions, phone, view):
    lang = view["locale"]
    for i, name in enumerate(labels):
        # A fresh entry clears the pin chosen in the dialog. Do not simulate a click by URL.
        main = await load(page, web + path, lang)
        intro = main.locator(".collection-intro")
        stage = intro.locator(".product-scene > .iso-stage:visible")
        await expect(stage.locator(".iso-scene[data-live]")).to_be_visible()
        await hide_stage(stage)
        choices = intro.locator(".collection-guide button")
        await expect(choices).to_have_count(3)
        if i == 0:
            await arrow_wrap(page, choices, lang)
        await expect(choices.nth(i)).to_have_attribute("aria-pressed", "false")
        await activate(page, choices.nth(i), phone)
        link = await collection_target(intro, lang, i, name)
        await expect(intro.locator(".collection-guide p")).to_contain_text(descriptions[i])
        view["captions"] += 1
        await activate(page, link, phone)
        await expect(page).to_have_url(web + guide_path(lang, i))
        await expect(page.locator("html")).to_have_attribute("lang", lang)
        await expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
        article = page.locator("#list details[open] article:visible")
        await expect(article).to_have_count(1)
        await expect(article.locator('[role="tabpanel"]:visible')).to_have_text(TEXT)
        await expect(article.locator(".permalink a")).to_have_attribute("href", web + guide_path(lang, i))
        await settle(page)
        view["handbook"] += 1


async def close_zoom(page, dialog, expand):
    await page.keyboard.press("Escape")
    await expect(dialog).to_be_hidden()
    await expect(expand).to_be_focused()
    await fit(expand)


async def visit(page, product, web, records, unchanged, view):
    lang = view["locale"]
    phone = view["width"] == 375
    prefix = "/en" if lang == "en" else ""
    entry = receipt.LIST[product]
    path = prefix + entry
    base = web + path
    desk = prefix + "/referrals"

    def step(name):
        # A failed step is never added to the completed list.
        if "step" in view:
            view["verified"].append(view["step"])
        view["step"] = name
        receipt.checkpoint(product, view, name)

    step("list")
    main = await ready(page, base, lang)
    await expect(page.locator(MENUS).first).to_be_enabled()
    await check_records(main, path, records)
    step("menus")
    language_index = await menu_checks(page, web, entry, phone, view)
    step("navigation")
    label, view["rail"], referral = await navigation(page, phone, product, path, lang)
    step("command")
    await command(page, phone, label)
    assert page.url == base
    step("filter")
    chosen = await filter_list(page, main, base, product, records, phone, view)
    await expect(page).to_have_url(base)
    step("records")
    await open_record(page, main, base, product, chosen, records, phone, view)
    step("detail")
    detail = await ready(page, base + "/" + chosen, lang)
    if product == "fori":
        heading = detail.locator("bdi:visible").filter(has_text=re.compile("^" + re.escape(records[chosen]) + "$"))
    else:
        heading = detail.locator("h1:visible")
    await expect(heading).to_have_text(records[chosen], use_inner_text=True)
    await expect(page.locator(COMMAND)).to_be_enabled()
    step("return")
    await use_link(page, label, phone)
    main = await ready(page, base, lang)
    await check_records(main, path, records)
    step("markers")
    if product == "moaref":
        await use_link(page, referral, phone)
        main = await ready(page, web + desk, lang)
        intro = main.locator(".collection-intro")
        labels = await moaref_inline(page, intro, phone, view)
        opener = intro.locator(".scene-expand")
    else:
        # The branch detail also has a PanelHeader. Next may retain its hidden
        # launcher in the same main after returning to the directory.
        opener = main.locator('button[aria-haspopup="dialog"]:has(svg.iso-scene):visible')
    await expect(opener).to_have_count(1)
    await expect(opener).to_have_accessible_name(TEXT)
    await activate(page, opener, phone)
    dialog = page.locator("dialog[open]")
    await expect(dialog).to_be_visible()
    await expect(dialog).to_have_accessible_name(TEXT)
    if product == "fori":
        steps = await fori_markers(page, dialog, phone, view)
        step("captions")
        await fori_captions(page, dialog, steps, phone, view)
        await close_zoom(page, dialog, opener)
    else:
        descriptions = await moaref_zoom(page, dialog, labels, phone, view)
        await close_zoom(page, dialog, opener)
        step("captions")
        await moaref_captions(page, web, desk, labels, descriptions, phone, view)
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
    location = urlsplit(page.url)
    return {
        "on_directory": int(location.path == path),
        "has_query": int(bool(location.query)),
        "search_boxes": await main.locator('[role="search"] input[type="search"]:visible').count(),
        "search_matches_query": await main.locator('[role="search"] input[type="search"]:visible').evaluate_all(
            """fields => fields.filter(field => field.value === (new URLSearchParams(location.search).get("q") ?? "")).length"""
        ),
        "mains": await main.count(),
        "headings": await main.locator("h1:visible").count(),
        "directory_links": await record_links(main, path).count(),
        "alerts": await main.locator('[role="alert"]:visible').count(),
        "matching_links": sum([await main.get_by_role("link", name=text, exact=True).count()
                               for text in records.values()]),
        "tables": await main.locator('table[aria-label]:visible').count(),
        "menu_triggers": await page.locator(MENUS).count(),
        "palette": await page.locator(".rcp-input:visible").count(),
        "pins": await page.locator("button[data-pin]:visible").count(),
        "all_launchers": await main.locator('button[aria-haspopup="dialog"]:has(svg.iso-scene)').count(),
        "visible_launchers": await main.locator('button[aria-haspopup="dialog"]:has(svg.iso-scene):visible').count(),
        "zoom": await page.locator("dialog[open]").count(),
        "articles": await page.locator("#list details[open] article:visible").count(),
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
    targets = {entry, "/referrals", "/reference/index.html", *(entry + "/" + key for key in records)}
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
                "menus": 0, "markers": 0, "captions": 0, "inline": 0, "handbook": 0, "labels": 0, **counters,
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

"""Black-box, signed-in keyboard and touch checks. Only per-step receipts leave the job."""

import asyncio
from datetime import date
import json
from pathlib import Path
import re
import traceback
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.async_api import TimeoutError as BrowserTimeout, async_playwright, expect

from shared_nav import DETAIL, MATRIX, STEPS, checkpoint

# Source list, destination of the feature menu, destination of the filtered rail.
ROUTES = {
    "tik": {"packages": "/packages", "wallet": "/wallet", "requests": "/requests"},
    "vaght": {"eventTypes": "/app/event-types", "links": "/app/links", "bookings": "/app/bookings"},
}
LANGUAGE = {"en": "Language", "fa": "زبان"}


def prefix(lang):
    return "/en" if lang == "en" else ""


async def travel(page, target, key="Tab", limit=90):
    """Exercise actual tab stops or the menu's roving focus. Do not script focus."""
    await expect(target).to_be_visible()
    for _ in range(limit):
        if await target.evaluate("el => el === document.activeElement"):
            return
        await page.keyboard.press(key)
        # Radix moves focus in a deferred callback on arrow keys.
        if key != "Tab":
            await page.evaluate("() => new Promise(done => requestAnimationFrame(done))")
    raise AssertionError("unreachable control")


async def press(page, target, mobile, *, menu=False):
    if mobile:
        await target.tap()
    else:
        await travel(page, target, "ArrowDown" if menu else "Tab", 18 if menu else 90)
        await page.keyboard.press("Enter")


async def escape(page, surface, opener):
    await page.keyboard.press("Escape")
    await expect(surface).to_be_hidden()
    await expect(opener).to_be_focused()


async def layout(page):
    await page.evaluate("""async () => {
        await document.fonts.ready;
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    }""")
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


async def command_blocked(page, control):
    await expect(control).to_be_focused()
    await page.keyboard.press("Control+k")
    await layout(page)
    await expect(page.locator(".rcp-panel")).to_have_count(0)
    await expect(control).to_be_focused()


async def destination(page, url, lang, title):
    await expect(page).to_have_url(url, timeout=14_000)
    await expect(page.locator("html")).to_have_attribute("lang", lang)
    await expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
    main = page.locator("main#main:visible")
    await expect(main.get_by_role("heading", level=1, name=title, exact=True)).to_be_visible(timeout=14_000)
    await expect(page.get_by_role("button", name=LANGUAGE[lang], exact=True)).to_be_enabled()
    await layout(page)


async def inspect_header(page, header, mobile):
    # Check every rendered header action, including the account and compact search
    # buttons, after the real fonts have loaded. A hidden sibling is not a target.
    buttons = header.locator("button:visible, a[href]:visible")
    assert await buttons.count() >= 6
    for control in await buttons.all():
        await expect(control).to_have_accessible_name(re.compile(r"\S"))
    assert await buttons.evaluate_all("""(nodes, touch) => nodes.every(node => {
        const b = node.getBoundingClientRect();
        const top = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2);
        const min = touch ? 24 : 1;  // Inline desktop text links can be a single line tall.
        return b.left >= -1 && b.right <= innerWidth + 1 && b.width >= min &&
               b.height >= min && top && node.contains(top);
    })""", mobile)
    if not mobile:
        toggle = header.locator('button[aria-controls="workspace-rail"]')
        for opened in (False, True):
            await press(page, toggle, False)
            await expect(toggle).to_have_attribute("aria-expanded", str(opened).lower())
            await expect(toggle).to_be_focused()
            await expect(page.locator("#workspace-rail")).to_be_visible(visible=opened)


async def appearance(page, header, mobile, lang, heading, url):
    theme = header.get_by_role("button", name="Theme" if lang == "en" else "پوسته", exact=True)
    for value, label in (("light", "Light" if lang == "en" else "روشن"),
                         ("dark", "Dark" if lang == "en" else "تیره")):
        await press(page, theme, mobile)
        item = page.get_by_role("menuitemradio", name=label, exact=True)
        await press(page, item, mobile, menu=True)
        await expect(page.get_by_role("menu")).to_be_hidden()
        await expect(theme).to_be_focused()
        await expect(page.locator("html")).to_have_attribute("data-theme", value)
        if value == "light":
            await page.reload()
            await destination(page, url, lang, heading)
            await expect(page.locator("html")).to_have_attribute("data-theme", value)


async def rail(page, header, shell, mobile, current, target, title):
    opener = header.locator('.workspace-brand button[aria-haspopup="dialog"]')
    drawer = page.get_by_role("dialog", name=shell["navigation"], exact=True)
    if mobile:
        await opener.tap()
    nav = (drawer if mobile else page.locator("#workspace-rail")).get_by_role(
        "navigation", name=shell["navigation"], exact=True,
    )
    await expect(nav.locator('a[aria-current="page"]')).to_have_attribute("href", current)
    search = nav.get_by_role("searchbox")
    if mobile:
        await search.tap()
    else:
        await travel(page, search)
    await search.fill("zzzz-no-matching-section")
    await expect(nav.get_by_role("status")).to_be_visible()
    await expect(nav.locator("li a")).to_have_count(0)
    if mobile:
        await command_blocked(page, search)
        await expect(search).to_have_value("zzzz-no-matching-section")
    await page.keyboard.press("Escape")
    await expect(search).to_have_value("")
    await expect(search).to_be_focused()
    if mobile:
        await escape(page, drawer, opener)
        await opener.tap()
    await expect(search).to_have_value("")
    await search.fill(title)
    link = nav.locator(f'a[href="{target}"]')
    await expect(link).to_have_accessible_name(title)
    await expect(nav.locator(f'a[href="{current}"]')).to_have_count(0)
    await press(page, link, mobile)
    if mobile:
        await expect(drawer).to_be_hidden()


async def command(page, header, mobile, label, *, choose):
    opener = header.locator("button.rcp-compact" if mobile else "button.rcp-field")
    if mobile:
        await opener.tap()
    else:
        await travel(page, opener)
        await page.keyboard.press("Enter" if choose else "Control+k")
    dialog = page.locator('.rcp-panel[role="dialog"]')
    await expect(dialog).to_have_accessible_name(re.compile(r"\S"))
    field = dialog.get_by_role("combobox")
    await expect(field).to_be_focused()
    await expect(field).to_have_value("")
    if not choose:
        await field.fill("zzzz-no-command")
        await expect(dialog.get_by_role("option")).to_have_count(0)
        await page.keyboard.press("Tab")
        await expect(dialog.locator(".rcp-dismiss")).to_be_focused()
        await page.keyboard.press("Shift+Tab")
        await expect(field).to_be_focused()
        await escape(page, dialog, opener)
        return
    await field.fill(label)
    option = dialog.get_by_role("option", name=label, exact=True)
    await expect(option).to_have_attribute("data-kind", "link")
    await expect(option).to_have_attribute("aria-selected", "true")
    await expect(field).to_have_attribute("aria-activedescendant", await option.get_attribute("id"))
    if mobile:
        await option.tap()
    else:
        await page.keyboard.press("Enter")
    await expect(dialog).to_be_hidden()


PANELS = {
    "tik": (("/requests", "requests", "Requests", "درخواست‌ها"),
            ("/verify", "verifyPage", "Verify a file", "بررسی مدرک")),
    "vaght": (("/app/bookings", "bookings", "Bookings", "رزروها"),
              ("/app/links", "links", "Booking links", "لینک‌های رزرو")),
}


async def reachable(node, minimum=24):
    await expect(node).to_have_accessible_name(re.compile(r"\S"))
    assert await node.evaluate("""(el, size) => {
        const b = el.getBoundingClientRect();
        return b.left >= -1 && b.right <= innerWidth + 1 && b.width >= size && b.height >= size
          && el.contains(document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2));
    }""", minimum)


async def geometry(stage):
    result = await stage.evaluate("""node => ({
        calm: matchMedia('(prefers-reduced-motion: reduce)').matches,
        parts: [...node.querySelectorAll('.iso-piece,.iso-cube')].map(el => el.getAttribute('transform')),
        moving: node.getAnimations({subtree: true}).some(a => a.playState === 'running'
          && a.effect?.getKeyframes().some(k => 'transform' in k || 'translate' in k))
    })""")
    assert result["calm"] and not result["moving"] and result["parts"]
    return result["parts"]


async def panel_routes(page, product, lang, labels, base, start, mobile, item, done):
    panel = page.locator('main#main:visible figure[data-size="panel"]:visible')
    stage = panel.locator(".iso-stage")
    pins = stage.locator("button.iso-pin")
    links = panel.locator(".iso-routes a[href]")
    caption = panel.locator('figcaption span[aria-live="polite"]')
    await expect(stage.locator(".iso-scene[data-live]")).to_be_visible()
    await expect(stage).to_have_accessible_name(re.compile(r"\S"))
    await expect(pins).to_have_count(2)
    await expect(links).to_have_count(2)
    await expect(caption).to_have_text(re.compile(r"\S"))
    names = [row[2 if lang == "en" else 3] for row in PANELS[product]]
    item.update(pins=0, destinations=0)
    if not mobile:
        await travel(page, pins.first)
    await layout(page)
    initial = await geometry(stage)
    for index in (1, 0):
        pin = pins.nth(index)
        await expect(pin).to_have_accessible_name(names[index])
        await expect(pin.locator('svg[aria-hidden="true"]')).to_be_visible()
        await expect(pin).to_have_attribute("aria-pressed", "false")
        before = await caption.inner_text()
        if mobile:
            await pin.tap()
        else:
            await page.keyboard.press("ArrowRight" if lang == "en" else "ArrowLeft")
            await expect(pin).to_be_focused()
            await page.keyboard.press("Enter")
        await expect(pin).to_have_attribute("aria-pressed", "true")
        await expect(stage.locator('[aria-pressed="true"]')).to_have_count(1)
        await expect(panel.locator('.iso-routes li[data-active="true"] a')).to_have_accessible_name(names[index])
        await expect(caption).not_to_have_text(before)
        await expect(caption).to_have_text(re.compile(r"\S"))
        await layout(page)
        await reachable(pin, 43.9)
        assert await geometry(stage) == initial
        item["pins"] += 1
    done("pins")

    for index, (path, key, _, _) in enumerate(PANELS[product]):
        await expect(stage.locator(".iso-scene[data-live]")).to_be_visible()
        await stage.evaluate("el => { el.style.display = 'none' }")
        await expect(stage).to_be_hidden()
        link = links.nth(index)
        await expect(link).to_have_accessible_name(names[index])
        await expect(link).to_have_attribute("href", prefix(lang) + path)
        await press(page, link, mobile)
        await destination(page, base + prefix(lang) + path, lang, labels[key]["title"])
        item["destinations"] += 1
        response = await page.goto(base + start, wait_until="domcontentloaded")
        assert response and response.ok
        await destination(page, base + start, lang, labels[next(iter(ROUTES[product]))]["title"])
    done("text-links")


HOST = "/studioplanner"


async def preview(page, link, path, title, base, lang, mobile):
    """Visit the actual new tab. Defer the locale verdict until both links have been tried."""
    href = await link.get_attribute("href")
    assert href in (path, "/en" + path)
    await expect(link).to_have_attribute("target", "_blank")
    async with page.context.expect_page(timeout=15_000) as opened:
        await press(page, link, mobile)
    tab = await opened.value
    try:
        await tab.wait_for_url(lambda u: u in (base + path, base + "/en" + path), timeout=14_000)
        actual = "en" if tab.url == base + "/en" + path else "fa"
        await destination(tab, base + prefix(actual) + path, actual, title)
        return actual == lang and href == prefix(lang) + path
    finally:
        await tab.close()


async def calendar(page, labels, lang, mobile, event, view, done):
    picker = page.get_by_role("region", name=labels["pickTime"], exact=True)
    grid = picker.get_by_role("table")
    month = picker.locator('h2[aria-live="polite"]')
    days = grid.locator("tbody td button:enabled")
    select = picker.get_by_role("combobox", name=labels["calendar"], exact=True)
    await expect(select).to_have_value("jalali")
    await expect(grid).to_have_attribute("aria-busy", "false", timeout=14_000)
    # At month end there may be fewer than two bookable days. Follow the actual pager.
    if await days.count() < 2:
        before = await month.inner_text()
        await press(page, picker.get_by_role("button", name=labels["nextMonth"], exact=True), mobile)
        await expect(month).not_to_have_text(before)
        await expect(grid).to_have_attribute("aria-busy", "false", timeout=14_000)
    headers = ["Sa", "Su", "Mo", "Tu", "We", "Th", "Fr"] if lang == "en" else list("شیدسچپج")
    await expect(grid.get_by_role("columnheader")).to_have_text(headers)
    await expect(grid).to_have_accessible_name(await month.inner_text())
    await expect(days.nth(1)).to_be_visible()
    if not mobile:
        await travel(page, days.first)
        for key, index in (("Tab", 1), ("Shift+Tab", 0), ("Tab", 1)):
            await page.keyboard.press(key)
            await expect(days.nth(index)).to_be_focused()

    async def selection(cal):
        await expect(grid).to_have_attribute("aria-busy", "false", timeout=14_000)
        await expect(grid).to_have_accessible_name(await month.inner_text())
        chosen = grid.locator('button[aria-pressed="true"]')
        await expect(chosen).to_have_count(1)
        await expect(chosen).to_be_enabled()
        name = await chosen.get_attribute("aria-label")
        assert name and (await chosen.inner_text()).strip() in name
        slots = page.get_by_role("region", name=name, exact=True).locator("li button")
        await expect(slots.first).to_be_visible(timeout=14_000)
        times = await slots.all_inner_texts()
        assert times and all(re.fullmatch(r"\d{1,2}:\d{2}", t) for t in times)
        await expect(slots.first).to_have_accessible_name(times[0])
        assert await select.input_value() == cal
        return chosen, name, slots, times

    def slot_read(cal):
        return page.expect_response(lambda r: (
            urlsplit(r.url).path == f'/api/v/event-types/{event["id"]}/slots'
            and parse_qs(urlsplit(r.url).query).get("cal") == [cal]
        ), timeout=14_000)

    async with slot_read("jalali") as read:
        await press(page, days.nth(1), mobile)
    response = await read.value
    assert response.ok
    requested = parse_qs(urlsplit(response.url).query)
    assert requested["from"] == requested["to"]
    chosen, day, slots, times = await selection("jalali")
    await expect(days.nth(1)).to_have_attribute("aria-pressed", "true")
    await reachable(chosen)
    # A slot click would reserve it. Verify actionability without committing.
    if mobile:
        await slots.first.tap(trial=True)
    else:
        await travel(page, slots.first)
    await reachable(slots.first)
    await layout(page)
    view["slot_count"] = len(times)
    done("date-grid")

    before = await month.inner_text()
    async with slot_read("gregorian") as read:
        if mobile:
            await select.tap(trial=True)
            await select.select_option("gregorian")
        else:
            await travel(page, select)
            await page.keyboard.press("End")
    response = await read.value
    assert response.ok
    updated = parse_qs(urlsplit(response.url).query)
    view["same_date"] = updated["from"] == updated["to"] == requested["from"]
    assert view["same_date"]
    await expect(month).not_to_have_text(before)
    chosen, new_day, _, updated_times = await selection("gregorian")
    target = date.fromisoformat(requested["from"][0])
    assert day != new_day and times == updated_times
    assert int(await chosen.inner_text()) == target.day
    assert await chosen.evaluate("el => el.closest('td').cellIndex") == (target.weekday() + 2) % 7
    await layout(page)
    done("calendar-switch")


async def guest_booking(guest, base, lang, mobile, event, archived, labels, view, done):
    page = await guest.new_page()
    home = prefix(lang) + HOST
    await page.goto(base + home)
    await destination(page, base + home, lang, "Studio Planner")
    main = page.locator("main#main:visible")
    await expect(main.get_by_text(archived["title"], exact=True)).to_have_count(0)
    path = home + "/" + event["slug"]
    link = main.locator(f'a[href="{path}"]')
    await expect(link).to_have_accessible_name(re.compile(re.escape(event["title"])))
    await press(page, link, mobile)
    await destination(page, base + path, lang, event["title"])
    done("public-list")
    await calendar(page, labels["book"], lang, mobile, event, view, done)


async def run_case(page, product, messages, base, issuer, email, password, first, second, lang, width,
                   done, view, new_guest):
    mobile = width == 375
    labels = messages[lang]
    shell = labels["shell"]
    home, quick, next_page = ROUTES[product]

    def route(key, selected=lang):
        return prefix(selected) + ROUTES[product][key]

    async def expect_page(key, selected=lang):
        await destination(page, base + route(key, selected), selected, messages[selected][key]["title"])

    start = route(home)
    header = page.locator("header.workspace-header:visible")
    await page.goto(base + "/api/auth/login?" + urlencode({"returnTo": start}))
    assert urlsplit(page.url).path == "/signin" and page.url.startswith(issuer + "/")
    login = page.locator('form[action="/signin"]')
    await login.locator("[name=email]").fill(email)
    await login.locator("[name=password]").fill(password)
    await press(page, login.locator("button[type=submit]"), mobile)
    await expect_page(home)
    done("signin")

    await inspect_header(page, header, mobile)
    done("header")
    account = header.get_by_role("button", name=re.compile("^" + re.escape(shell["account"]) + " ·"))
    await press(page, account, mobile)
    menu = page.get_by_role("menu")
    await expect(menu.get_by_role("menuitem", name=shell["signOut"], exact=True)).to_be_visible()
    await escape(page, menu, account)
    done("account")
    await appearance(page, header, mobile, lang, labels[home]["title"], base + start)
    done("theme")

    other = "fa" if lang == "en" else "en"
    for source, selected in ((lang, other), (other, lang)):
        toggle = header.get_by_role("button", name=LANGUAGE[source], exact=True)
        await press(page, toggle, mobile)
        item = menu.locator(f'a[hreflang="{selected}"]')
        await expect(item).to_have_attribute("href", route(home, selected))
        await press(page, item, mobile, menu=True)
        await expect_page(home, selected)
    done("language")

    feature = header.locator("button.feature-menu-trigger")
    await press(page, feature, mobile)
    shortcut = menu.locator(f'a[href="{route(quick)}"]')
    await expect(shortcut).to_be_visible()
    await expect(shortcut).to_have_accessible_name(re.compile(r"\S"))
    await page.keyboard.press("Home")
    await command_blocked(page, menu.locator('[role^="menuitem"]:visible:not([aria-disabled="true"])').first)
    view["menu_shortcut_guard"] = True
    await escape(page, menu, feature)
    await press(page, feature, mobile)
    await press(page, shortcut, mobile, menu=True)
    await expect_page(quick)
    done("feature-menu")

    await rail(page, header, shell, mobile, route(quick), route(next_page), shell[next_page])
    await expect_page(next_page)
    if mobile:
        view["drawer_shortcut_guard"] = True
    done("navigation")
    await command(page, header, mobile, shell[home], choose=False)
    done("command-dialog")
    await command(page, header, mobile, shell[home], choose=True)
    await expect_page(home)
    # Use the history entry just created by selecting the real command.
    opener = header.locator("button.rcp-compact:visible" if mobile else "button.rcp-field:visible")
    await press(page, opener, mobile)
    palette = page.locator('.rcp-panel[role="dialog"]')
    query = palette.get_by_role("combobox")
    await expect(query).to_be_focused()
    await query.fill("zzzz-history")
    await expect(palette.get_by_role("option")).to_have_count(0)
    await expect(query).to_have_value("zzzz-history")
    await page.go_back(wait_until="commit")
    await expect_page(next_page)
    await expect(palette).to_be_hidden()
    await page.go_forward(wait_until="commit")
    await expect_page(home)
    await expect(palette).to_be_hidden()
    await command(page, header, mobile, shell[home], choose=False)
    view["command_history"] = True
    done("command-return")
    await panel_routes(page, product, lang, labels, base, start, mobile, view, done)

    # Two distinct records prevent an empty list or an inert filter from passing.
    field = "name_" + lang if product == "tik" else "title"
    title = first[field]
    main = page.locator("main#main:visible")
    def item(record):
        region = main
        if product == "vaght":
            region = main.locator(f'li a[href="{start}/{record["id"]}"]')
        return region.get_by_text(record[field], exact=True)

    primary = item(first)
    alternate = item(second)
    await expect(primary).to_be_visible()
    await expect(alternate).to_be_visible()
    search = main.get_by_role("searchbox")
    if mobile:
        await search.tap()
    else:
        await travel(page, search)
    await search.fill(title)
    await expect(alternate).to_have_count(0)
    await expect(primary).to_be_visible()
    if product == "vaght":
        assert parse_qs(urlsplit(page.url).query).get("q") == [title]
        await page.reload()
        await expect(search).to_have_value(title)
        await expect(primary).to_be_visible()
        await expect(alternate).to_have_count(0)
    done("filter")

    if product == "tik":
        opener = main.get_by_role("button", name=labels["packages"]["archive"], exact=True)
        alert = page.get_by_role("alertdialog", name=labels["packages"]["archiveTitle"], exact=True)
        cancel = alert.get_by_role("button", name=labels["common"]["cancel"], exact=True)
        await press(page, opener, mobile)
        await expect(cancel).to_be_focused()
        await expect(alert).to_have_accessible_description(labels["packages"]["archiveBody"])
        confirm = alert.get_by_role("button", name=labels["packages"]["archive"], exact=True)
        for key in ("Tab", "Shift+Tab"):
            for control in (confirm, cancel):
                await page.keyboard.press(key)
                await expect(control).to_be_focused()
                await reachable(control)
        await command_blocked(page, cancel)
        view["archive_shortcut_guard"] = True
        done("dialog-order")
        await escape(page, alert, opener)
        await press(page, opener, mobile)
        await expect(cancel).to_be_focused()
        await press(page, cancel, mobile)
        await expect(alert).to_be_hidden()
        await expect(opener).to_be_focused()
        await expect(search).to_have_value(title)
        await expect(primary).to_be_visible()
        await expect(alternate).to_have_count(0)
        done("archive-cancel")
    else:
        path = start + "/" + first["id"]
        await press(page, main.locator(f'a[href="{path}"]'), mobile)
        await destination(page, base + path, lang, title)
        await expect(main.locator('input[name="title"]')).to_have_value(title)
        await expect(main.locator('input[name="slug"]')).to_have_value(first["slug"])
        done("event-detail")
        public = HOST + "/" + first["slug"]
        link = main.locator(f'a[target="_blank"][href$="{public}"]')
        view["event_locale"] = await preview(page, link, public, title, base, lang, mobile)
        done("event-preview")
        # Follow the rendered breadcrumb before judging its destination. A correct
        # title on the detail page does not prove that the return link keeps EN.
        crumb = main.locator('nav[aria-label="breadcrumb"]').get_by_role(
            "link", name=labels[home]["title"], exact=True,
        )
        await press(page, crumb, mobile)
        await page.wait_for_url(lambda u: urlsplit(u).path in (route(home, lang), route(home, other)))
        assert urlsplit(page.url).path == start
        await expect_page(home)
        await expect(primary).to_be_visible()
        done("breadcrumb-return")
        dashboard = prefix(lang) + "/app"
        await rail(page, header, shell, mobile, start, dashboard, shell["today"])
        await destination(page, base + dashboard, lang, labels["today"]["title"])
        link = main.get_by_role("link", name=labels["today"]["viewPage"], exact=True)
        view["host_locale"] = await preview(page, link, HOST, "Studio Planner", base, lang, mobile)
        done("host-preview")
        guest = await new_guest()
        try:
            await guest_booking(guest, base, lang, mobile, first, second, labels, view, done)
        finally:
            await guest.close()
        assert view["host_locale"] and view["event_locale"]
        done("preview-locale")


async def inspect_workspace(product, repo, issuer, base, email, password, first, second):
    messages = {lang: json.loads((repo / "apps/web/src/i18n/messages" / f"{lang}.json").read_bytes())
                for lang in ("en", "fa")}
    cases = {}
    async with async_playwright() as play:
        browser = await play.chromium.launch(executable_path="/usr/bin/chromium", args=[
            "--disable-background-networking", "--disable-dev-shm-usage", "--disable-gpu",
            "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1",
        ])
        try:
            for lang, width in MATRIX:
                item = {"passed": False, "verified": [], "phase": "signin"}
                cases[f"{lang}-{width}"] = item
                expected = (*STEPS, *DETAIL[product])

                def done(step):
                    assert step == expected[len(item["verified"])]
                    item["verified"].append(step)
                    item["phase"] = (expected[len(item["verified"])]
                                     if len(item["verified"]) < len(expected) else "network")
                    checkpoint(product, "browser", cases=cases)

                checkpoint(product, "browser", cases=cases)
                errors = []
                blocked = []

                async def open_context(*, signed_in=False):
                    ctx = await browser.new_context(
                        viewport={"width": width, "height": 812 if width == 375 else 940},
                        has_touch=width == 375, is_mobile=width == 375, reduced_motion="reduce",
                        locale="fa-IR" if lang == "fa" else "en-US", timezone_id="Asia/Tehran",
                        service_workers="block", color_scheme="dark",
                    )
                    ctx.set_default_timeout(9_000)
                    ctx.set_default_navigation_timeout(20_000)
                    ctx.on("page", lambda tab: tab.on("pageerror", lambda _: errors.append(1)))

                    async def guard(route):
                        request = route.request
                        local = request.url.startswith(base + "/") or (
                            signed_in and request.url.startswith(issuer + "/")
                        )
                        if local and (
                            request.method in ("GET", "HEAD")
                            or (signed_in and request.url == issuer + "/signin" and request.method == "POST")
                        ):
                            return await route.continue_()
                        blocked.append(1)
                        await route.abort()

                    await ctx.route("**/*", guard)
                    return ctx

                context = await open_context(signed_in=True)
                page = await context.new_page()
                try:
                    async with asyncio.timeout(95):
                        await run_case(page, product, messages, base, issuer, email, password,
                                       first, second, lang, width, done, item, open_context)
                        await layout(page)
                        assert not errors and not blocked and len(context.pages) == 1
                        assert item["menu_shortcut_guard"] and item["command_history"]
                        assert width != 375 or item["drawer_shortcut_guard"]
                        assert product != "tik" or item["archive_shortcut_guard"]
                        assert item["verified"] == list(expected)
                        item.update(passed=True, phase="complete")
                except Exception as error:
                    item["error"] = "timeout" if isinstance(error, (TimeoutError, BrowserTimeout)) else "check"
                    item["lines"] = [frame.lineno for frame in traceback.extract_tb(error.__traceback__)
                                     if Path(frame.filename).name == "shared_views.py"][-4:]
                    if item["phase"] == "filter" and not page.is_closed():
                        main = page.locator("main#main:visible")
                        item["filter_state"] = {
                            "lists": await main.locator("ul:visible").count(),
                            "titles": await main.get_by_text(first.get("title", "n/a"), exact=True).count(),
                            "matches": await main.locator(f'a[href$="/{first["id"]}"]:visible').count(),
                            "search": await main.get_by_role("searchbox").count(),
                            "alerts": await main.get_by_role("alert").count(),
                            "links": await main.locator('a[href*="/event-types/"]:visible').count(),
                        }
                    if item["phase"] == "breadcrumb-return":
                        path = urlsplit(page.url).path
                        home = ROUTES[product]["eventTypes"]
                        item["destination"] = (
                            "bare" if path == home else "english" if path == "/en" + home else "other"
                        )
                finally:
                    await context.close()
                    item.update(page_errors=len(errors), blocked=len(blocked))
                    if item["passed"] and (errors or blocked):
                        item.update(passed=False, phase="network", error="check")
                    checkpoint(product, "browser", cases=cases)
        finally:
            await browser.close()
    return all(case["passed"] for case in cases.values())

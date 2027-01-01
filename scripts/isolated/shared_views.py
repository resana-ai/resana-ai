"""Black-box, signed-in keyboard and touch checks. Only per-step receipts leave the job."""

import asyncio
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


async def run_case(page, product, messages, base, issuer, email, password, first, second, lang, width, done):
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
    await escape(page, menu, feature)
    await press(page, feature, mobile)
    await press(page, shortcut, mobile, menu=True)
    await expect_page(quick)
    done("feature-menu")

    await rail(page, header, shell, mobile, route(quick), route(next_page), shell[next_page])
    await expect_page(next_page)
    done("navigation")
    await command(page, header, mobile, shell[home], choose=False)
    done("command-dialog")
    await command(page, header, mobile, shell[home], choose=True)
    await expect_page(home)
    done("command-return")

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
                context = await browser.new_context(
                    viewport={"width": width, "height": 812 if width == 375 else 940},
                    has_touch=width == 375, is_mobile=width == 375, reduced_motion="reduce",
                    locale="fa-IR" if lang == "fa" else "en-US", timezone_id="Asia/Tehran",
                    service_workers="block", color_scheme="dark",
                )
                page = await context.new_page()
                page.set_default_timeout(9_000)
                page.set_default_navigation_timeout(20_000)
                errors = []
                blocked = []

                async def guard(route):
                    request = route.request
                    if request.url.startswith((base + "/", issuer + "/")) and (
                        request.method in ("GET", "HEAD")
                        or (request.url == issuer + "/signin" and request.method == "POST")
                    ):
                        return await route.continue_()
                    blocked.append(1)
                    await route.abort()

                await context.route("**/*", guard)
                page.on("pageerror", lambda _: errors.append(1))
                try:
                    async with asyncio.timeout(95):
                        await run_case(page, product, messages, base, issuer, email, password,
                                       first, second, lang, width, done)
                        await layout(page)
                        assert not errors and not blocked and len(context.pages) == 1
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

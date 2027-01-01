"""A fresh real sign-in for each language/viewport. No browser storage is imported."""

import asyncio
import json
from pathlib import Path
import re
import traceback
from urllib.parse import urlencode, urlsplit

from playwright.async_api import TimeoutError as BrowserTimeout, async_playwright, expect

import receipt

TEXT = re.compile(r"\S")
LANGUAGE = {"en": "Language", "fa": "زبان"}
PANEL = 'figure[data-size="panel"]:visible'
PALETTE = '.rcp-panel[role="dialog"]:visible'


def local(lang, path):
    return ("/en" if lang == "en" else "") + path


def home_title(product, labels):
    namespace = {"tavan": "assessments", "sohbat": "kits", "shafaf": "me"}[product]
    return labels[namespace]["title"]


def link_titles(product, lang, labels):
    if product == "shafaf":
        return labels["me"]["contributions"], labels["calc"]["title"]
    if product == "sohbat":
        return labels["kits"]["bank"], labels["interviews"]["title"]
    title = "Assessment planner" if lang == "en" else "برنامه‌ریز ارزیابی"
    return title, labels["items"]["title"]


async def settle(page):
    await page.evaluate("""async () => {
        await document.fonts.ready;
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
    }""")
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


async def target(control, size=1):
    await expect(control).to_have_accessible_name(TEXT)
    assert await control.evaluate("""(el, size) => {
        const r = el.getBoundingClientRect();
        return r.left >= -1 && r.right <= innerWidth + 1 && r.width >= size && r.height >= size
          && el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
    }""", size)


async def travel(page, control, *, menu=False, reverse=False):
    """Use the actual tab order or the menu's roving focus, without scripted focus."""
    await expect(control).to_be_visible()
    key = "ArrowDown" if menu else "Shift+Tab" if reverse else "Tab"
    for _ in range(45 if menu else 160):
        if await control.evaluate("el => el === document.activeElement"):
            return
        await page.keyboard.press(key)
        if menu:
            await page.evaluate("() => new Promise(done => requestAnimationFrame(done))")
    raise AssertionError("control unreachable")


async def press(page, control, mobile, *, menu=False):
    await expect(control).to_have_accessible_name(TEXT)
    if mobile:
        await control.tap()
    else:
        await travel(page, control, menu=menu)
        await page.keyboard.press("Enter")


async def escape(page, overlay, opener):
    await page.keyboard.press("Escape")
    await expect(overlay).to_be_hidden()
    await expect(opener).to_be_focused()


async def destination(page, url, lang, title):
    await expect(page).to_have_url(url, timeout=20_000)
    await expect(page.locator("html")).to_have_attribute("lang", lang)
    await expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
    main = page.locator("main#main:visible")
    await expect(main.get_by_role("heading", name=title, level=1, exact=True)).to_be_visible(timeout=18_000)
    await expect(page.get_by_role("button", name=LANGUAGE[lang], exact=True)).to_be_enabled()
    await settle(page)
    return main


async def header_checks(page, header, product, mobile, path, labels, view):
    await expect(header.locator(".feature-menu-trigger:visible")).to_have_count(1)
    if product == "shafaf":
        # The narrow account header hides the visible wordmark. Its home link
        # still needs to identify this product when the icon is decorative.
        view["header_probe"] = "home"
        home = header.locator('a:is([href="/"], [href="/en"], [href="/en/"]):visible')
        await expect(home).to_have_count(1)
        await expect(home).to_have_accessible_name(re.compile(re.escape(labels["meta"]["name"])))
        if not mobile:
            view["header_probe"] = "inline-account"
            await expect(header.locator(f'a[href="{path}"]:visible')).to_be_visible()
            await expect(header.locator('form[action="/api/auth/logout"] button:visible')).to_be_visible()
    view["header_probe"] = "menu-count"
    triggers = header.locator('button[aria-haspopup="menu"]:visible')
    await expect(triggers).to_have_count(receipt.menu_count(product, mobile))
    view["header_probe"] = "controls"
    controls = header.locator('button:visible, a[href]:not([href="#main"]):visible')
    assert await controls.count() >= 5
    for index, item in enumerate(await controls.all(), start=1):
        view["header_control"] = index
        await target(item, 24 if mobile else 1)
    del view["header_control"]
    if product != "shafaf" and not mobile:
        view["header_probe"] = "rail-toggle"
        toggle = header.locator('button[aria-controls="workspace-rail"]')
        for expanded in (False, True):
            await press(page, toggle, False)
            await expect(toggle).to_be_focused()
            await expect(toggle).to_have_attribute("aria-expanded", str(expanded).lower())
            await expect(page.locator("#workspace-rail")).to_be_visible(visible=expanded)
    del view["header_probe"]
    return triggers


async def menus(page, triggers, mobile, view):
    for trigger in await triggers.all():
        await press(page, trigger, mobile)
        menu = page.get_by_role("menu")
        await expect(menu).to_have_count(1)
        items = menu.locator('[role^="menuitem"]:visible:not([aria-disabled="true"])')
        await expect(items.first).to_be_visible()
        if await trigger.evaluate("el => el.classList.contains('feature-menu-trigger')"):
            assert await menu.locator('a[href*="section=handbook"]').count() >= 2
        for key, item in (("End", items.last), ("Home", items.first)):
            await page.keyboard.press(key)
            await expect(item).to_be_focused()
            await settle(page)
            await target(item)
        await page.keyboard.press("Control+k")
        await settle(page)
        await expect(page.locator('[role="dialog"]:visible')).to_have_count(0)
        await expect(menu).to_be_visible()
        await expect(items.first).to_be_focused()
        view["menu_guards"] += 1
        await escape(page, menu, trigger)
        view["menus"] += 1


async def languages(page, product, web, lang, messages, mobile, view):
    alternate = "fa" if lang == "en" else "en"
    for source, other in ((lang, alternate), (alternate, lang)):
        route = local(other, receipt.START[product])
        opener = page.get_by_role("button", name=LANGUAGE[source], exact=True)
        await press(page, opener, mobile)
        item = page.get_by_role("menu").locator(f'a[hreflang="{other}"]')
        await expect(item).to_have_attribute("href", route)
        await press(page, item, mobile, menu=True)
        await destination(page, web + route, other, home_title(product, messages[other]))
        view["switches"] += 1


async def rail(page, product, mobile, path, labels):
    if product == "shafaf":
        # Shafaf's account screen shows an inline grid at both widths.
        nav = page.locator("main#main:visible > nav")
        await expect(nav.locator('[aria-current="page"]')).to_have_attribute("href", path)
        links = nav.locator("li a:visible")
        assert await links.count() >= 3
        await travel(page, links.first)
        for index, link in enumerate(await links.all()):
            if index:
                await page.keyboard.press("Tab")
            await expect(link).to_be_focused()
            await target(link, 24)
        return
    opener = page.locator('.workspace-brand button[aria-haspopup="dialog"]:visible')
    drawer = page.get_by_role("dialog", name=labels["shell"]["navigation"], exact=True)
    if mobile:
        await opener.tap()
    frame = drawer if mobile else page.locator("#workspace-rail")
    nav = frame.locator(".workspace-nav")
    field = nav.get_by_role("searchbox")
    if mobile:
        await field.tap()
    else:
        await travel(page, field)
    active = nav.locator('a[aria-current="page"]')
    await expect(active).to_have_attribute("href", path)
    title = labels["shell"]["assessments" if product == "tavan" else "kits"]
    initial = await nav.locator("li a:visible").count()
    assert initial >= 7
    await field.fill(title)
    await expect(nav.locator("li a:visible")).not_to_have_count(initial)
    await expect(active).to_be_visible()
    await field.fill("No such section 8237")
    await expect(nav.get_by_role("status")).to_be_visible()
    await expect(nav.locator("li a")).to_have_count(0)
    if mobile:
        await expect(field).to_be_focused()
        await page.keyboard.press("Control+k")
        await settle(page)
        await expect(page.locator(".rcp-panel")).to_have_count(0)
        await expect(field).to_be_focused()
        await expect(field).to_have_value("No such section 8237")
    await page.keyboard.press("Escape")
    await expect(field).to_have_value("")
    await expect(field).to_be_focused()
    await expect(nav.locator("li a:visible")).to_have_count(initial)
    if mobile:
        await escape(page, drawer, opener)


async def open_command(page, product, mobile):
    account = product == "shafaf"
    if account:
        opener = page.locator("main#main:visible > nav button[aria-keyshortcuts]")
    else:
        opener = page.locator(".workspace-header button.rcp-compact:visible" if mobile
                              else ".workspace-header button.rcp-field:visible")
    if mobile:
        await opener.tap()
    else:
        await travel(page, opener)
        await page.keyboard.press("Control+k")
    dialog = page.get_by_role("dialog") if account else page.locator(PALETTE)
    await expect(dialog).to_have_accessible_name(TEXT)
    field = dialog.get_by_role("searchbox") if account else dialog.locator("input.rcp-input")
    await expect(field).to_be_focused()
    await expect(field).to_have_value("")
    return opener, dialog, field


async def commands(page, product, mobile, labels, path):
    opener, dialog, field = await open_command(page, product, mobile)
    await field.fill("No such section 8237")
    if product == "shafaf":
        await expect(dialog.get_by_role("status")).to_be_visible()
        await field.fill(labels["nav"]["me"])
        await page.keyboard.press("ArrowDown")
        await expect(dialog.locator(f'a[href="{path}"]')).to_be_focused()
    else:
        await expect(dialog.get_by_role("option")).to_have_count(0)
        await page.keyboard.press("Tab")
        await expect(dialog.locator(".rcp-dismiss")).to_be_focused()
        await page.keyboard.press("Shift+Tab")
        await expect(field).to_be_focused()
    await escape(page, dialog, opener)


async def command_history(page, product, lang, labels, web, mobile, url, title, view):
    """Traverse the real link's history entries with an unfinished command."""
    _, dialog, field = await open_command(page, product, mobile)
    await field.fill("No such section 8237")
    await expect(field).to_have_value("No such section 8237")
    if product == "shafaf":
        await expect(dialog.get_by_role("status")).to_be_visible()
    else:
        await expect(dialog.get_by_role("option")).to_have_count(0)
    await page.go_back(wait_until="commit")
    home = web + local(lang, receipt.START[product])
    await destination(page, home, lang, home_title(product, labels))
    await expect(dialog).to_be_hidden()
    await page.go_forward(wait_until="commit")
    await destination(page, url, lang, title)
    await expect(dialog).to_be_hidden()
    opener, dialog, _ = await open_command(page, product, mobile)
    await escape(page, dialog, opener)
    view["command_history"] = True


async def geometry(stage):
    state = await stage.evaluate("""node => ({
      quiet: matchMedia('(prefers-reduced-motion: reduce)').matches,
      parts: [...node.querySelectorAll('.iso-piece,.iso-cube')].map(el => el.getAttribute('transform')),
      pins: [...node.querySelectorAll('.iso-pin')].map(el => [el.style.left, el.style.top]),
      moving: node.getAnimations({subtree: true}).some(a => a.playState === 'running'
        && a.effect?.getKeyframes().some(k => 'transform' in k || 'translate' in k))
    })""")
    assert state["quiet"] and not state["moving"] and state["parts"]
    assert len(state["pins"]) == 2 and all(v.endswith("%") for xy in state["pins"] for v in xy)
    return state


async def pins(page, panel, mobile, lang, view):
    stage = panel.locator(".iso-stage")
    await expect(stage.locator(".iso-scene[data-live]")).to_be_visible()
    await expect(stage).to_have_accessible_name(TEXT)
    controls = stage.locator("button.iso-pin")
    links = panel.locator(".iso-routes a[href]")
    caption = panel.locator('figcaption span[aria-live="polite"]')
    await expect(controls).to_have_count(2)
    await expect(links).to_have_count(2)
    await expect(caption).to_have_text(TEXT)
    names = [(await link.inner_text()).strip() for link in await links.all()]
    assert len(set(names)) == 2 and all(names)
    for index, name in enumerate(names):
        await expect(controls.nth(index)).to_have_accessible_name(name)
        await expect(links.nth(index)).to_have_accessible_name(name)
    await travel(page, controls.first)
    await settle(page)
    baseline = await geometry(stage)
    previous = await caption.text_content()
    for index in (1, 0):
        button = controls.nth(index)
        await expect(button).to_have_attribute("aria-pressed", "false")
        if mobile:
            await button.tap()
        else:
            await page.keyboard.press("ArrowRight" if lang == "en" else "ArrowLeft")
            await expect(button).to_be_focused()
            await page.keyboard.press("Enter")
        await expect(button).to_have_attribute("aria-pressed", "true")
        await expect(stage.locator('[aria-pressed="true"]')).to_have_count(1)
        await expect(panel.locator('.iso-routes li[data-active="true"] a')).to_have_accessible_name(names[index])
        await expect(caption).not_to_have_text(previous)
        await expect(caption).to_have_text(TEXT)
        previous = await caption.text_content()
        await settle(page)
        await target(button, 43.9)
        assert await geometry(stage) == baseline
        view["pins"] += 1
    return names


async def text_links(page, product, web, lang, labels, mobile, names, view):
    """Use the normal rendered caption links when the entire illustration is hidden."""
    start = web + local(lang, receipt.START[product])
    titles = link_titles(product, lang, labels)
    # Finish on the contribution list in Shafaf to visit the owner's editor there.
    for index in (1, 0):
        panel = page.locator("main:visible").locator(PANEL)
        art = panel.locator(".iso-stage")
        await expect(art.locator("svg[data-live]")).to_be_visible()
        await art.evaluate("node => {node.style.display = 'none'}")
        await expect(art).to_be_hidden()
        link = panel.locator(".iso-routes a[href]").nth(index)
        href = local(lang, receipt.ROUTES[product][index])
        await expect(link).to_have_attribute("href", href)
        await expect(link).to_have_accessible_name(names[index])
        await press(page, link, mobile)
        await destination(page, web + href, lang, titles[index])
        view["destinations"] += 1
        if index or product != "shafaf":
            response = await page.goto(start, wait_until="domcontentloaded")
            assert response and response.ok
            await destination(page, start, lang, home_title(product, labels))


async def drafts(page, product, web, labels, lang, records, mobile):
    path = local(lang, receipt.START[product])
    first, other = records if lang == "en" else reversed(records)
    main = page.locator("main#main:visible")
    def row(item):
        return main.locator(f'tbody a[href="{path}/{item["id"]}"]:visible')

    for item in records:
        await expect(row(item)).to_have_text(item["title"], use_inner_text=True)
    search = main.locator('form[role="search"]:visible')
    field = search.locator('input[name="q"]')
    await expect(field).to_have_accessible_name(TEXT)
    if mobile:
        await field.tap()
    else:
        await travel(page, field)
    needle = first["title"].split()[0]
    await field.fill(needle)
    filtered = web + path + "?" + urlencode({"q": needle})
    await expect(page).to_have_url(filtered)
    await expect(row(first)).to_be_visible()
    await expect(row(other)).to_have_count(0)
    response = await page.reload(wait_until="domcontentloaded")
    assert response and response.ok
    await destination(page, filtered, lang, home_title(product, labels))
    await expect(field).to_have_value(needle)
    await expect(row(first)).to_be_visible()
    await expect(row(other)).to_have_count(0)
    clear = search.locator('button[type="button"]')
    await press(page, clear, mobile)
    await expect(page).to_have_url(web + path)
    await expect(field).to_have_value("")
    await expect(row(other)).to_be_visible()
    return first, row(first)


async def draft_detail(page, product, lang, labels, web, first, link, mobile, done, view):
    path = local(lang, receipt.START[product])
    url = web + path + "/" + first["id"]
    await press(page, link, mobile)
    main = await destination(page, url, lang, first["title"])
    await command_history(page, product, lang, labels, web, mobile, url, first["title"], view)
    if product == "tavan":
        control = main.locator('input[name="deadline_days"]:visible')
        previous = str(first["deadline"])
        draft = "۹" if lang == "fa" else "9"
    else:
        control = main.get_by_role("textbox", name=labels["kits"]["name"], exact=True)
        previous = first["title"]
        draft = previous + (" جدید" if lang == "fa" else " revision")
    await expect(control).to_be_editable()
    await expect(control).to_have_accessible_name(TEXT)
    await expect(control).to_have_value(previous)
    done("detail")
    if mobile:
        await control.tap()
    else:
        await travel(page, control)
    await control.fill(draft)
    await expect(control).to_have_value(draft)
    # Restore the value without submitting. Reread the draft from a fresh document.
    await control.fill(previous)
    await expect(control).to_have_value(previous)
    response = await page.reload(wait_until="domcontentloaded")
    assert response and response.ok
    await destination(page, url, lang, first["title"])
    await expect(control).to_have_value(previous)
    done("form")

    if product == "sohbat":
        # Practice and hiring both have a "Templates" entry in English. Follow the
        # actual kit breadcrumb instead of picking a command by its position.
        breadcrumb = main.locator('nav[aria-label="breadcrumb"]:visible').get_by_role(
            "link", name=labels["kits"]["title"], exact=True,
        )
        await expect(breadcrumb).to_have_attribute("href", path)
        await press(page, breadcrumb, mobile)
        await destination(page, web + path, lang, home_title(product, labels))
        await expect(link).to_have_text(first["title"], use_inner_text=True)
        return

    # Return through Tavan's navigation palette. Only activate an exact link.
    opener = page.locator(".workspace-header button.rcp-compact:visible" if mobile
                          else ".workspace-header button.rcp-field:visible")
    await press(page, opener, mobile)
    field = page.locator(PALETTE + " input.rcp-input")
    await expect(field).to_be_focused()
    label = labels["shell"]["assessments"]
    await field.fill(label)
    option = page.locator(PALETTE + ' .rcp-option[data-kind="link"]').filter(
        has=page.locator(".rcp-text").filter(has_text=re.compile("^" + re.escape(label) + "$"))
    )
    await expect(option).to_have_count(1)
    if mobile:
        await option.tap()
    else:
        for _ in range(await page.locator(PALETTE + " .rcp-option").count()):
            if await option.get_attribute("aria-selected") == "true":
                break
            await page.keyboard.press("ArrowDown")
        await expect(option).to_have_attribute("aria-selected", "true")
        selected = await option.get_attribute("id")
        assert selected
        await expect(field).to_have_attribute("aria-activedescendant", selected)
        await page.keyboard.press("Enter")
    await destination(page, web + path, lang, home_title(product, labels))
    await expect(link).to_have_text(first["title"], use_inner_text=True)


async def contributions(page, lang, labels, web, records, mobile, done, view):
    main = page.locator("main#main:visible")
    rows = main.get_by_test_id("contribution-interview")
    await expect(rows).to_have_count(2)
    me = labels["me"]
    for record in records:
        row = rows.filter(has_text=record["story"])
        await expect(row).to_have_count(1)
        await expect(row.get_by_text(me["statusValue"]["pending_moderation"], exact=True)).to_be_visible()
    done("records")
    item = records[0 if lang == "en" else 1]
    selected = rows.filter(has_text=item["story"])
    opener = selected.get_by_role("button", name=me["editInterview"], exact=True)
    dialog = page.get_by_role("dialog", name=me["editInterview"], exact=True)
    description = dialog.locator('textarea[maxlength="3000"]')
    save = dialog.locator('button[type="submit"]')

    async def open_editor():
        await press(page, opener, mobile)
        await expect(dialog).to_be_visible()
        await expect(description).to_have_accessible_name(TEXT)
        await expect(description).to_have_value(item["story"])
        await expect(dialog.locator('textarea[maxlength="600"]')).to_have_value(item["question"])
        await expect(save).to_be_disabled()

    await open_editor()
    done("detail")
    if mobile:
        await description.tap()
    else:
        await travel(page, description)
    await description.fill(item["story"] + (" نسخه دوم" if lang == "fa" else " Revised."))
    await expect(save).to_be_enabled()
    await escape(page, dialog, opener)
    view["edit_focus_returns"] = 1
    await open_editor()
    await escape(page, dialog, opener)
    view["edit_focus_returns"] += 1

    delete = selected.get_by_role("button", name=labels["common"]["delete"], exact=True)
    await press(page, delete, mobile)
    alert = page.get_by_role("alertdialog", name=me["deleteOne"], exact=True)
    cancel = alert.get_by_role("button", name=labels["common"]["cancel"], exact=True)
    confirm = alert.get_by_role("button", name=labels["common"]["delete"], exact=True)
    await expect(cancel).to_be_focused()
    await page.keyboard.press("Tab")
    await expect(confirm).to_be_focused()
    await page.keyboard.press("Shift+Tab")
    await expect(cancel).to_be_focused()
    await press(page, cancel, mobile)
    await expect(alert).to_be_hidden()
    await expect(delete).to_be_focused()
    await expect(rows).to_have_count(2)
    view["delete_cancel_return"] = True
    done("form")
    account = main.locator('nav a[aria-current="page"]')
    path = local(lang, "/me")
    await expect(account).to_have_attribute("href", path)
    await press(page, account, mobile)
    await destination(page, web + path, lang, me["title"])


async def visit(page, product, web, issuer, email, password, records, messages, view, unchanged):
    lang = view["key"].split("-")[0]
    mobile = view["key"].endswith("-375")
    labels = messages[lang]
    path = local(lang, receipt.START[product])
    home = web + path

    def done(step):
        assert view["step"] == step and receipt.STEPS[len(view["verified"])] == step
        view["verified"].append(step)
        view["step"] = (receipt.STEPS[len(view["verified"])]
                        if len(view["verified"]) < len(receipt.STEPS) else "complete")
        receipt.checkpoint(product, view)

    response = await page.goto(web + "/api/auth/login?" + urlencode({"returnTo": path}))
    assert response and response.ok and page.url.startswith(issuer + "/") and urlsplit(page.url).path == "/signin"
    login = page.locator('form[action="/signin"]:visible')
    await login.locator("[name=email]").fill(email)
    await login.locator("[name=password]").fill(password)
    await press(page, login.locator("button[type=submit]"), mobile)
    await destination(page, home, lang, home_title(product, labels))
    assert view["callbacks"] == view["signins"] == 1
    done("signin")
    header = page.locator("header.site-header:visible" if product == "shafaf" else "header.workspace-header:visible")
    triggers = await header_checks(page, header, product, mobile, path, labels, view)
    done("header")
    await menus(page, triggers, mobile, view)
    done("menus")
    await languages(page, product, web, lang, messages, mobile, view)
    done("language")
    await rail(page, product, mobile, path, labels)
    if mobile and product != "shafaf":
        view["drawer_shortcut_guard"] = True
    done("navigation")
    await commands(page, product, mobile, labels, path)
    assert page.url == home
    done("command")
    panel = page.locator("main#main:visible").locator(PANEL)
    names = await pins(page, panel, mobile, lang, view)
    done("pins")
    await text_links(page, product, web, lang, labels, mobile, names, view)
    done("text-links")
    if product == "shafaf":
        await command_history(page, product, lang, labels, web, mobile,
                              web + local(lang, receipt.ROUTES[product][0]), labels["me"]["contributions"], view)
        await contributions(page, lang, labels, web, records, mobile, done, view)
    else:
        first, link = await drafts(page, product, web, labels, lang, records, mobile)
        done("records")
        await draft_detail(page, product, lang, labels, web, first, link, mobile, done, view)
    view["records"] = len(records)
    await settle(page)
    await expect(page).to_have_url(home)
    done("return")
    await unchanged()
    assert len(page.context.pages) == 1 and view["callbacks"] == view["signins"] == 1
    assert view["blocked"] == view["page_errors"] == view["http_errors"] == 0
    done("unchanged")


async def device(browser, product, issuer, web, email, password, records, messages, unchanged, lang, width):
    mobile = width == 375
    view = {
        "key": f"{lang}-{width}", "step": "signin", "verified": [], "menus": 0, "menu_guards": 0, "switches": 0,
        "pins": 0, "destinations": 0, "callbacks": 0, "signins": 0,
        "blocked": 0, "page_errors": 0, "http_errors": 0,
    }
    receipt.checkpoint(product, view)
    context = await browser.new_context(
        viewport={"width": width, "height": 812 if mobile else 940}, is_mobile=mobile, has_touch=mobile,
        locale="fa-IR" if lang == "fa" else "en-US", timezone_id="Asia/Tehran", color_scheme="dark",
        reduced_motion="reduce", service_workers="block", accept_downloads=False,
    )

    async def guard(route):
        request = route.request
        if request.url.startswith((web + "/", issuer + "/")) and request.method in ("GET", "HEAD"):
            return await route.continue_()
        if (request.url == issuer + "/signin" and request.method == "POST"
                and request.resource_type == "document" and view["step"] == "signin" and not view["signins"]):
            view["signins"] += 1
            return await route.continue_()
        view["blocked"] += 1
        await route.abort()

    def response(result):
        if result.request.resource_type == "document" and result.url.startswith(web + "/"):
            if urlsplit(result.url).path == "/api/auth/callback":
                view["callbacks"] += 1
        # Do not mistake an absent image or a speculative prefetch for a page visit.
        if result.request.resource_type == "document" and result.status >= 400:
            view["http_errors"] += 1
            view["last_status"] = result.status

    def page_error(_):
        view["page_errors"] += 1

    try:
        await context.route("**/*", guard)
        page = await context.new_page()
        page.set_default_timeout(10_000)
        page.set_default_navigation_timeout(22_000)
        page.on("response", response)
        page.on("pageerror", page_error)
        async with asyncio.timeout(115):
            await visit(page, product, web, issuer, email, password, records, messages, view, unchanged)
    except Exception as exc:
        view["error"] = "timeout" if isinstance(exc, (BrowserTimeout, TimeoutError)) else "check"
        view["lines"] = [frame.lineno for frame in traceback.extract_tb(exc.__traceback__)
                         if Path(frame.filename).name == "panel_views.py"][-4:]
    finally:
        await context.close()
        receipt.checkpoint(product, view)


async def inspect_workspace(product, repo, issuer, web, email, password, records, unchanged):
    messages = {lang: json.loads((repo / f"apps/web/src/i18n/messages/{lang}.json").read_bytes())
                for lang in ("en", "fa")}
    async with async_playwright() as engine:
        browser = await engine.chromium.launch(
            executable_path="/usr/bin/chromium", headless=True,
            args=["--disable-background-networking", "--disable-dev-shm-usage", "--disable-gpu",
                  "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1"],
        )
        try:
            for lang, width in receipt.DEVICES:
                await device(browser, product, issuer, web, email, password, records, messages,
                             unchanged, lang, width)
                # A selector failure can leave other views worth checking. A write cannot.
                await unchanged()
        finally:
            await browser.close()

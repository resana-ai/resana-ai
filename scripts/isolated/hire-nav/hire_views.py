"""One real project in four fresh Chromium contexts. No browser state is saved."""

import asyncio
from contextlib import suppress
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import async_playwright, expect

import receipt

MESSAGES = Path("/work/src/niroo/apps/web/src/i18n/messages")


def prefix(lang):
    return "/fa" if lang == "fa" else ""


async def failure_state(page):
    # Return only counts and flags. No markup, field values or location strings.
    return await page.evaluate("""() => {
        const visible = selector => [...document.querySelectorAll(selector)].filter(
            node => node.getClientRects().length && getComputedStyle(node).visibility === "visible"
        );
        const count = selector => visible(selector).length;
        const root = document.documentElement;
        const path = location.pathname;
        const hires = root.lang === "fa" ? "/fa/hires" : "/hires";
        const links = visible("nav a").filter(a => a.getAttribute("href") === hires);
        const current = links.filter(a => a.getAttribute("aria-current") === "page");
        const dialog = document.querySelector("dialog[open]");
        return {
            list: path === hires,
            detail: path.startsWith(hires + "/"),
            query: new URLSearchParams(location.search).has("q"),
            persian: root.lang === "fa",
            rtl: root.dir === "rtl",
            dark: root.dataset.theme === "dark",
            overflow: root.scrollWidth > innerWidth + 1,
            main_overflow: visible("main").some(node => node.scrollWidth > node.clientWidth + 1),
            headings: count("main h1"),
            list_links: links.length,
            current_workspace: current.filter(a => !a.closest("main")).length,
            current_filters: current.filter(a => a.closest("main")).length,
            cards: count("main a.hire-entry"),
            searches: count('main input[type="search"]'),
            busy: count('main section[aria-busy="true"]'),
            owner_messages: count('main [data-from="owner"]'),
            dialogs: count("dialog[open]"),
            focus_in_dialog: Boolean(dialog?.contains(document.activeElement)),
            focus_on_button: document.activeElement?.tagName === "BUTTON",
            pins: count("dialog[open] button[data-pin]"),
            selected_pins: count('dialog[open] button[data-pin][aria-current="step"]'),
            pressed: count('dialog[open] button[aria-pressed="true"]'),
        };
    }""")


async def activate(control, touch):
    await expect(control).to_be_visible()
    if touch:
        await control.tap()
    else:
        await control.focus()
        await expect(control).to_be_focused()
        await control.press("Enter")


async def fit(control, minimum=0):
    await expect(control).to_be_visible()
    await control.scroll_into_view_if_needed()
    left, right, width, height, overflow = await control.evaluate("""node => {
        const box = node.getBoundingClientRect();
        return [box.left, innerWidth - box.right, box.width, box.height, node.scrollWidth - node.clientWidth];
    }""")
    assert left >= -1 and right >= -1
    assert width >= minimum - 0.5 and height >= minimum - 0.5
    assert overflow <= 1


async def chrome(page, lang, title):
    html = page.locator("html")
    await expect(html).to_have_attribute("lang", lang)
    await expect(html).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
    await expect(page.locator("main h1:visible")).to_have_text(title)
    # Linux renders Ctrl K after hydration, including in the hidden wide header.
    await expect(page.locator("header.workspace-top .rcp-field kbd")).to_have_text("Ctrl K")
    await page.evaluate("() => document.fonts.ready.then(() => true)")
    await fit(page.locator("header.workspace-top"))
    assert await page.evaluate("""() => document.documentElement.scrollWidth <= innerWidth + 1
        && document.querySelector("main").scrollWidth <= document.querySelector("main").clientWidth + 1""")


async def palette(page, touch, lang, approvals, web, view):
    launcher = page.locator("header.workspace-top .rcp-compact:visible" if touch
                            else "header.workspace-top .rcp-field:visible")
    dialog = page.get_by_role("dialog", name="جست‌وجو و دستیار" if lang == "fa" else "Command menu")
    field = dialog.get_by_role("combobox")
    await activate(launcher, touch)
    await expect(field).to_be_focused()
    await fit(dialog)
    options = dialog.get_by_role("option")
    await field.press("End")
    await expect(options.last).to_have_attribute("aria-selected", "true")
    await field.press("ArrowDown")
    await expect(options.first).to_have_attribute("aria-selected", "true")
    await expect(field).to_have_attribute("aria-activedescendant", await options.first.get_attribute("id"))
    await field.press("Tab")
    await expect(dialog.locator("button.rcp-close")).to_be_focused()
    await page.keyboard.press("Shift+Tab")
    await expect(field).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(dialog).to_be_hidden()
    await expect(launcher).to_be_focused()
    receipt.checked(view, "palette")
    if touch:
        await launcher.tap()
    else:
        await page.keyboard.press("Control+k")
    await expect(field).to_be_focused()
    await field.fill(approvals["title"])
    target = dialog.get_by_role("option", name=approvals["title"], exact=True)
    await expect(target).to_have_attribute("aria-selected", "true")
    if touch:
        await target.tap()
    else:
        await field.press("Enter")
    await expect(dialog).to_be_hidden()
    destination = web + prefix(lang) + "/approvals"
    await expect(page).to_have_url(destination)
    await chrome(page, lang, approvals["title"])
    tabs = page.get_by_role("navigation", name=approvals["views"], exact=True)
    history = tabs.get_by_role("link", name=approvals["tabs"]["history"], exact=True)
    await activate(history, touch)
    await expect(page).to_have_url(destination + "?view=history")
    await expect(history).to_have_attribute("aria-current", "page")
    await expect(page.locator("main").get_by_text(approvals["emptyHistory"], exact=True)).to_be_visible()
    receipt.checked(view, "approvals")


async def return_to_hires(page, touch, web, lang, labels, card):
    route = prefix(lang) + "/hires"
    workspace = page.get_by_role("navigation", name=labels["nav"]["label"], exact=True)
    link = workspace.get_by_role("link", name=labels["nav"]["hires"], exact=True)
    await expect(workspace).to_have_count(1)
    await expect(link).to_have_attribute("href", route)
    await fit(link, 44 if touch else 0)
    await activate(link, touch)
    await expect(page).to_have_url(web + route)
    await chrome(page, lang, labels["hireList"]["title"])
    # The Active filter and workspace link point to the same default route.
    filters = page.get_by_role("navigation", name=labels["hireList"]["filter"], exact=True)
    active = filters.get_by_role("link", name=labels["hireList"]["filters"]["active"], exact=True)
    await expect(link).to_have_attribute("aria-current", "page")
    await expect(active).to_have_attribute("href", route)
    await expect(active).to_have_attribute("aria-current", "page")
    await expect(card).to_be_visible()


async def diagram(page, touch, lang):
    name = "نمای بزرگ روند استخدام" if lang == "fa" else "Explore hiring steps"
    launch = page.get_by_role("button", name=name, exact=True)
    await activate(launch, touch)
    dialog = page.get_by_role("dialog", name=name, exact=True)
    await fit(dialog)
    pins = dialog.locator("button[data-pin]")
    choices = dialog.locator("button[aria-pressed]")
    caption = dialog.locator("p[aria-live=polite]")
    await expect(pins).to_have_count(3)
    await expect(choices).to_have_count(3)
    texts = []
    for index in range(3):
        pin, choice = pins.nth(index), choices.nth(index)
        await fit(pin, 44)
        await expect(pin).to_have_attribute("title", (await choice.inner_text()).strip())
        await expect(pin).to_have_attribute("aria-controls", await caption.get_attribute("id"))
        if touch or index == 0:
            await activate(pin, touch)
        else:
            await page.keyboard.press("ArrowLeft" if lang == "fa" else "ArrowRight")
            await expect(pin).to_be_focused()
        await expect(pin).to_have_attribute("aria-current", "step")
        await expect(choice).to_have_attribute("aria-pressed", "true")
        await expect(caption).to_have_text(re.compile(r"\S"))
        if texts:
            await expect(caption).not_to_have_text(texts[-1])
        texts.append((await caption.inner_text()).strip())
    assert len(set(texts)) == 3
    await activate(choices.first, touch)
    await expect(pins.first).to_have_attribute("aria-current", "step")
    await expect(caption).to_have_text(texts[0])
    await page.keyboard.press("Escape")
    await expect(dialog).to_be_hidden()
    await expect(launch).to_be_focused()


async def project_filter(page, touch, web, lang, card, view, messages, project):
    other = "fa" if lang == "en" else "en"
    root = web + prefix(lang) + "/hires"
    control = page.locator("header.workspace-top" if touch else "aside.chrome-scope")
    filters = page.get_by_role("region", name=re.compile(r"^(?:Project filters|فیلتر پروژه‌ها)$"))
    search = filters.get_by_role("searchbox")
    status = filters.get_by_role("status")
    one = "۱ پروژه" if lang == "fa" else "1 project"
    zero = "۰ پروژه" if lang == "fa" else "0 projects"
    clear = filters.get_by_role("button", name="پاک کردن همه" if lang == "fa" else "Clear all", exact=True)
    await expect(status).to_have_text(one)
    await search.fill("Orchard")
    await expect(page).to_have_url(root + "?q=Orchard")
    await expect(status).to_have_text(zero)
    cards = page.locator("main a.hire-entry:visible")
    await expect(cards).to_have_count(0)
    await search.fill("Cashier")
    await expect(page).to_have_url(root + "?q=Cashier")
    await expect(status).to_have_text(one)
    await expect(card).to_be_visible()
    receipt.checked(view, "search")
    for target in (other, lang):
        switch = control.locator(f'button[lang="{target}"]')
        await fit(switch, 44)
        await activate(switch, touch)
        await expect(page).to_have_url(web + prefix(target) + "/hires?q=Cashier")
        await chrome(page, target, messages[target]["hireList"]["title"])
        await expect(search).to_have_value("Cashier")
        await expect(status).to_have_text("۱ پروژه" if target == "fa" else "1 project")
        await expect(cards).to_have_attribute("href", f"{prefix(target)}/hires/{project}")
        await expect(cards.locator("h3")).to_have_text("Cashier")
    receipt.checked(view, "language")
    chrome_text = messages[lang]["chrome"]

    def toggle(mode):
        label = chrome_text["theme"].replace("{theme}", chrome_text["themes"][mode])
        return control.get_by_role("button", name=label, exact=True)

    await expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    for current, next_mode in (("dark", "light"), ("light", "system"), ("system", "dark")):
        await activate(toggle(current), touch)
        await expect(toggle(next_mode)).to_be_visible()
        # The emulated OS is light. Both explicit light and system must render light.
        await expect(page.locator("html")).to_have_attribute(
            "data-theme", "dark" if next_mode == "dark" else "light",
        )
    receipt.checked(view, "theme")
    await activate(clear, touch)
    await expect(page).to_have_url(root)
    await expect(search).to_have_value("")
    await expect(status).to_have_text(one)
    await expect(card).to_be_visible()
    receipt.checked(view, "clear")


async def navigate(page, view, lang, touch, web, project, request, auth, messages):
    labels = messages[lang]
    route = prefix(lang) + "/hires"
    start = web + route + "?show=all"
    result = await page.goto(start, wait_until="domcontentloaded")
    assert result is not None and result.status == 200
    await expect(page).to_have_url(start)
    await chrome(page, lang, labels["hireList"]["title"])
    assert auth == ["login", "authorize", "callback"]
    card = page.locator(f'main a.hire-entry[href="{route}/{project}"]:visible')
    await expect(card.locator("h3")).to_have_text("Cashier")
    receipt.checked(view, "sign-in")
    await palette(page, touch, lang, labels["approvals"], web, view)
    await return_to_hires(page, touch, web, lang, labels, card)
    receipt.checked(view, "navigation")
    await diagram(page, touch, lang)
    receipt.checked(view, "diagram")
    await project_filter(page, touch, web, lang, card, view, messages, project)
    await activate(card, touch)
    await expect(page).to_have_url(web + route + "/" + project)
    await chrome(page, lang, "Cashier")
    await expect(page.locator('main [data-from="owner"]')).to_have_text(request)
    receipt.checked(view, "project")
    actions = labels["hire"]["actions"]
    opener = page.locator("main header").get_by_role("button", name=actions["cancel"], exact=True)
    await activate(opener, touch)
    confirm = page.get_by_role("dialog", name=actions["confirm"]["cancel"]["title"], exact=True)
    await fit(confirm)
    keep = confirm.get_by_role("button", name=actions["keep"], exact=True)
    await expect(keep).to_be_focused()
    if touch:
        await keep.tap()
    else:
        await page.keyboard.press("Escape")
    await expect(confirm).to_be_hidden()
    await expect(opener).to_be_focused()
    await expect(page.locator('main [data-from="owner"]')).to_have_text(request)
    receipt.checked(view, "dismiss")


async def visit(browser, core, owner, web, project, request, unchanged, messages, lang, width):
    view = f"{lang}-{width}"
    touch = width == 375
    receipt.start(view, touch)
    context = await browser.new_context(
        locale="fa-IR" if lang == "fa" else "en-GB", timezone_id="Asia/Tehran",
        viewport={"width": width, "height": 812 if touch else 900}, has_touch=touch,
        reduced_motion="reduce", color_scheme="light", service_workers="block", accept_downloads=False,
    )
    auth = []
    steps = {
        (web, "/auth/login"): "login",
        (core.base_url, "/oauth/authorize"): "authorize",
        (web, "/auth/callback"): "callback",
    }
    allowed = {web, core.base_url}
    errors = blocked = failed = 0

    def origin(url):
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"

    async def local_reads(route):
        nonlocal blocked
        req = route.request
        if origin(req.url) not in allowed or req.method not in ("GET", "HEAD"):
            blocked += 1
            await route.abort()
        else:
            await route.continue_()

    def observe(response):
        nonlocal failed
        req = response.request
        if origin(req.url) not in allowed or response.status >= 400:
            failed += 1
        step = steps.get((origin(req.url), urlsplit(req.url).path))
        if step and req.is_navigation_request() and 300 <= response.status < 400:
            auth.append(step)

    def page_error(_error):
        nonlocal errors
        errors += 1

    passed = False
    try:
        await context.route("**/*", local_reads)
        # Same synthetic Core account as career/views.py. Niroo must establish
        # its own session through a real browser redirect on each visit.
        await context.add_cookies([
            {"name": key, "value": value, "url": core.base_url}
            for key, value in owner.browser.cookies.items()
        ])
        page = await context.new_page()
        page.set_default_timeout(12_000)
        page.on("pageerror", page_error)
        context.on("response", observe)
        try:
            await navigate(page, view, lang, touch, web, project, request, auth, messages)
        except Exception:
            with suppress(Exception):
                state = await asyncio.wait_for(failure_state(page), timeout=2)
                data = receipt.read()
                data["views"][view]["at_failure"] = state
                receipt.write(data)
            raise
        assert len(context.pages) == 1 and auth == ["login", "authorize", "callback"]
        await unchanged()
        receipt.checked(view, "unchanged")
        passed = True
    finally:
        await context.close()
        receipt.finish(view, passed=passed, errors=errors, forbidden=blocked, failed=failed)
    assert receipt.read()["views"][view]["passed"]


async def run_matrix(core, owner, web, project, request, unchanged):
    messages = {lang: json.loads((MESSAGES / f"{lang}.json").read_bytes()) for lang in ("en", "fa")}
    passed = True
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            executable_path="/usr/bin/chromium", headless=True,
            args=["--disable-background-networking", "--disable-component-update"],
        )
        try:
            for lang, width in receipt.VIEWS:
                try:
                    await visit(
                        browser, core, owner, web, project, request, unchanged, messages, lang, width,
                    )
                except Exception as exc:
                    passed = False
                    # Isolate an individual view failure. Never serialize the
                    # browser exception itself, page text or redirect addresses.
                    data = receipt.read()
                    row = data["views"][f"{lang}-{width}"]
                    index = len(row["verified"])
                    row["stopped_at"] = (
                        receipt.CHECKS[index] if index < len(receipt.CHECKS) else "view-verdict"
                    )
                    if isinstance(exc, PlaywrightTimeout):
                        row["reason"] = "timeout"
                    elif "strict mode violation" in str(exc):
                        row["reason"] = "ambiguous-control"
                    elif isinstance(exc, AssertionError):
                        row["reason"] = "assertion"
                    else:
                        row["reason"] = "view-error"
                    row["lines"] = []
                    line = exc.__traceback__
                    while line:
                        if line.tb_frame.f_code.co_filename == __file__:
                            row["line"] = line.tb_lineno
                            row["lines"].append(line.tb_lineno)
                        line = line.tb_next
                    row["passed"] = False
                    receipt.write(data)
                    await unchanged()
        finally:
            await browser.close()
    return passed

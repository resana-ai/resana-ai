"""Read-only Chromium journeys using the real browser redirect for each view."""

import asyncio
from contextlib import suppress
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import async_playwright, expect

import receipt

SECOND = {"kadr": "/reports", "ahanroba": "/campaigns", "pazir": "/calendar"}
TITLES = {
    "kadr": ("jobs", "reports"),
    "ahanroba": ("pools", "campaigns"),
    "pazir": ("newHires", "calendar"),
}
GUIDES = {
    "ahanroba": ("talent-pools", "search-and-save", "daily-follow-ups"),
    "pazir": ("contract-review", "hire-intake", "task-follow-up"),
}


def titles(slug, lang):
    src = Path("/work/src") / slug / "apps/web/src"
    if slug == "ahanroba":
        return [json.loads((src / f"messages/{lang}/{key}.json").read_bytes())[key]["title"]
                for key in TITLES[slug]]
    messages = json.loads((src / f"i18n/messages/{lang}.json").read_bytes())
    return [messages[key]["title"] for key in TITLES[slug]]


async def press(control, touch):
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
        const b = node.getBoundingClientRect();
        return [b.left, innerWidth - b.right, b.width, b.height, node.scrollWidth - node.clientWidth];
    }""")
    assert left >= -1 and right >= -1
    assert width >= minimum - 0.5 and height >= minimum - 0.5
    assert overflow <= 1


async def layout(page, lang):
    html = page.locator("html")
    await expect(html).to_have_attribute("lang", lang)
    await expect(html).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
    await page.evaluate("() => document.fonts.ready.then(() => true)")
    assert await page.evaluate("""() => matchMedia("(prefers-reduced-motion: reduce)").matches
        && document.documentElement.scrollWidth <= innerWidth + 1""")


class Panel:
    def __init__(self, slug, page, view, web, lang, rows):
        self.slug, self.page, self.view, self.web = slug, page, view, web
        self.lang, self.touch = lang, view["touch"]
        default = "fa" if slug == "pazir" else "en"
        self.prefix = "" if lang == default else "/" + lang
        root = self.prefix + receipt.LIST[slug]
        self.list_path = root + ("?status=all" if slug == "kadr" else "")
        self.target = self.prefix + SECOND[slug]
        suffix = "/edit" if slug == "kadr" else ""
        self.records = {f"{root}/{key}{suffix}": value for key, value in rows.items()}
        self.list_title, self.target_title = titles(slug, lang)
        self.heading = page.locator("main h1:visible")
        self.header = page.locator("header.workspace-top:visible" if slug == "kadr"
                                   else "header.workspace-bar:visible")
        if slug == "ahanroba":
            # Both the drawer and the notification popover are Radix dialog triggers.
            phrases = Path("/work/src/ahanroba/apps/web/src/messages") / lang / "core.json"
            label = json.loads(phrases.read_bytes())["shell"]["openMenu"]
            self.trigger = self.header.get_by_role("button", name=label, exact=True).and_(
                self.header.locator('button[aria-haspopup="dialog"][data-state]:visible')
            )
        else:
            self.trigger = self.header.locator("#kadr-nav-trigger" if slug == "kadr" else
                                               'button[aria-haspopup="dialog"][data-state]:visible')
        self.rail = (page.get_by_role("dialog").filter(has=page.get_by_role("searchbox"))
                     if self.touch else page.locator("aside#kadr-nav:visible" if slug == "kadr"
                                                     else "aside#workspace-nav:visible"))

    def done(self, step):
        assert step == receipt.STEPS[len(self.view["verified"])]
        self.view["verified"].append(step)
        receipt.checkpoint(self.slug, self.view)

    def link(self, path):
        return self.page.locator(f'main a[href="{path}"]:visible')

    async def listing(self):
        await expect(self.page).to_have_url(self.web + self.list_path)
        await expect(self.heading).to_have_text(self.list_title)
        for path, name in self.records.items():
            link = self.link(path)
            await expect(link).to_be_visible()
            await expect(link).to_contain_text(name)
        await expect(self.header).to_be_visible()
        if self.slug == "kadr":
            scene = self.zoom().locator("svg.iso-scene[data-live]")
        else:
            scene = self.page.locator(".collection-intro > .product-scene > .iso-stage > svg[data-live]")
        await expect(scene).to_be_visible()
        await layout(self.page, self.lang)

    async def sidebar(self):
        if self.touch:
            await press(self.trigger, True)
        field = self.rail.get_by_role("searchbox")
        target = self.rail.locator(f'a[href="{self.target}"]')
        await expect(target).to_be_visible()
        await expect(self.rail.locator('a[aria-current="page"]')).to_have_attribute(
            "href", self.prefix + receipt.LIST[self.slug],
        )
        await field.fill("zz-no-such-page")
        await expect(self.rail.get_by_role("status")).to_have_text(re.compile(r"\S"))
        await expect(target).to_have_count(0)
        await field.press("Escape")
        await expect(field).to_have_value("")
        await expect(target).to_be_visible()
        await field.press("Tab")
        assert await self.rail.evaluate("el => el.contains(document.activeElement)")
        if self.touch:
            await self.page.keyboard.press("Escape")
            await expect(self.rail).to_be_hidden()
            await expect(self.trigger).to_be_focused()
        self.done("sidebar")

    async def palette(self):
        if self.slug == "pazir":
            opener = self.header.locator(".rcp-compact:visible" if self.touch else ".rcp-field:visible")
        else:
            opener = self.header.locator('button[aria-haspopup="dialog"]:has(kbd):visible')
        dialog = self.page.get_by_role("dialog").filter(has=self.page.get_by_role("combobox"))
        field = dialog.get_by_role("combobox")
        name = "بستن جست‌وجو" if self.lang == "fa" else "Close search"
        close = dialog.get_by_role("button", name=name, exact=True)
        await press(opener, self.touch)
        await expect(field).to_be_focused()
        await fit(close, 44)
        selected = dialog.locator('[role="option"][aria-selected="true"]')
        await expect(selected).to_have_count(1)
        first = await selected.get_attribute("id")
        assert first
        await field.press("ArrowDown")
        await expect(selected).not_to_have_attribute("id", first)
        await expect(selected).to_have_count(1)
        await expect(field).to_have_attribute("aria-activedescendant", await selected.get_attribute("id"))
        await field.press("Tab")
        await expect(close).to_be_focused()
        await self.page.keyboard.press("Shift+Tab")
        await expect(field).to_be_focused()
        if self.touch:
            await close.tap()
        else:
            await field.press("Escape")
        await expect(dialog).to_be_hidden()
        await expect(opener).to_be_focused()
        await expect(self.page).to_have_url(self.web + self.list_path)
        self.done("palette")

    def zoom(self):
        if self.slug == "kadr":
            name = "نمای بزرگ روند استخدام" if self.lang == "fa" else "Explore hiring steps"
            return self.page.get_by_role("button", name=name, exact=True)
        return self.page.locator(".collection-intro .scene-expand")

    async def scene(self):
        launch = self.zoom()
        modal = self.page.locator("dialog[open]")
        kadr = self.slug == "kadr"
        if kadr:
            await press(launch, self.touch)
            await fit(modal)
            host = modal
            pins = host.locator("button[data-pin]")
            choices = host.locator("button[aria-pressed]")
            caption = host.locator("p[aria-live]")
        else:
            host = self.page.locator(".collection-intro")
            pins = host.locator(".product-scene > .iso-stage > button[data-pin]")
            choices = host.locator(".collection-guide button[aria-pressed]")
            caption = host.locator(".collection-guide p[aria-live]")
        await expect(pins).to_have_count(3)
        await expect(choices).to_have_count(3)
        await expect(caption).to_be_visible()
        texts = {}
        arrow = "ArrowLeft" if self.lang == "fa" else "ArrowRight"
        for index in range(3):
            self.view["index"] = index
            pin, choice = pins.nth(index), choices.nth(index)
            await fit(pin, 44)
            await expect(pin).to_have_attribute("data-pin", str(index))
            label = await pin.get_attribute("title" if kadr else "aria-label")
            assert label
            await expect(choice).to_have_accessible_name(label)
            if kadr:
                await expect(pin).to_have_attribute("aria-controls", await caption.get_attribute("id"))
            if self.touch or index == 0:
                await press(pin, self.touch)
            else:
                await self.page.keyboard.press(arrow)
                await expect(pin).to_be_focused()
                if not kadr:
                    await pin.press("Enter")
            attr, value = ("aria-current", "step") if kadr else ("aria-pressed", "true")
            await expect(pin).to_have_attribute(attr, value)
            await expect(choice).to_have_attribute("aria-pressed", "true")
            await expect(caption).to_have_text(re.compile(r"\S"))
            if index:
                await expect(caption).not_to_have_text(texts[index - 1])
            texts[index] = (await caption.inner_text()).strip()
        assert len(set(texts.values())) == 3
        self.view["markers"] = len(texts)
        self.done("markers")

        if kadr and not self.touch:
            await self.page.keyboard.press("Tab")
            await expect(choices.last).to_be_focused()
        for index in range(3):
            self.view["index"] = index
            choice = choices.nth(index)
            await fit(choice, 44)
            if kadr and not self.touch:
                await self.page.keyboard.press("Home" if index == 0 else arrow)
                await expect(choice).to_be_focused()
            else:
                await press(choice, self.touch)
            await expect(choice).to_have_attribute("aria-pressed", "true")
            await expect(pins.nth(index)).to_have_attribute(attr, value)
            await expect(caption).to_have_text(texts[index])
            if not kadr:
                link = host.locator(".collection-guide nav a").nth(index)
                href = urlsplit(await link.get_attribute("href"))
                assert not href.netloc and not href.scheme and href.path == "/reference/index.html"
                assert parse_qs(href.query) == {
                    "lang": [self.lang], "section": ["handbook"], "item": [GUIDES[self.slug][index]],
                }
        if not kadr:
            await choices.last.press("Escape")
            await expect(choices.last).to_have_attribute("aria-pressed", "false")
            await press(launch, self.touch)
            await fit(modal)
            await expect(modal.locator("button[data-pin]")).to_have_count(3)
        await self.page.keyboard.press("Escape")
        await expect(modal).to_be_hidden()
        await expect(launch).to_be_focused()
        await expect(self.page).to_have_url(self.web + self.list_path)
        self.view.pop("index")
        self.view["alternatives"] = 3
        self.done("alternatives")

    async def pool_form(self, mode, expected):
        folder = Path("/work/src/ahanroba/apps/web/src/messages") / self.lang
        common = json.loads((folder / "core.json").read_bytes())["common"]
        title = json.loads((folder / "pools.json").read_bytes())["pools"][mode]
        route = self.page.url
        self.view["pool_dialog"] = mode
        self.view["pool_step"] = "open"
        opener = self.page.locator("main").get_by_role(
            "button", name=common["actions"] if mode == "edit" else title, exact=True,
        )
        await press(opener, self.touch)
        if mode == "edit":
            item = self.page.get_by_role("menuitem", name=title, exact=True)
            await press(item, self.touch)
        self.view["pool_step"] = "draft"
        form = self.page.get_by_role("dialog", name=title, exact=True)
        await expect(form).to_be_visible()
        # Record geometry, never field contents. A portal can overflow without
        # affecting the root viewport or any visible control on the page.
        self.view.setdefault("pool_geometry", {})[mode] = await form.evaluate("""panel => {
          const edges = n => {
            const b = n.getBoundingClientRect();
            return [Math.round(b.left), Math.round(b.right), n.scrollWidth - n.clientWidth];
          };
          const [start,end] = edges(panel);
          const nodes = [...panel.querySelectorAll('*')].filter(el => el instanceof HTMLElement);
          const rows = nodes.map((n,i) => {
            const [left,right,over] = edges(n);
            return {index:i, parent:nodes.indexOf(n.parentElement), tag:n.tagName.toLowerCase(),
              left:left-start, right:end-right, over, position:getComputedStyle(n).position,
              hidden:n.classList.contains('sr-only'), dir:getComputedStyle(n).direction};
          });
          return {panel:edges(panel), children:rows.filter(x =>
            x.over>1 || x.left < -1 || x.right < -1).slice(0,20)};
        }""")
        await fit(form)
        field = form.locator("#pool-name")
        await expect(field).to_have_value(expected)
        await field.fill("Temporary pool name")
        await expect(field).to_be_focused()
        await expect(field).to_have_value("Temporary pool name")
        self.view["pool_step"] = "dismiss"
        if self.touch:
            await press(form.get_by_role("button", name=common["cancel"], exact=True), True)
        else:
            await field.press("Escape")
        await expect(form).to_have_count(0)
        self.view["pool_step"] = "focus-return"
        await expect(opener).to_be_focused()
        await expect(self.page).to_have_url(route)
        await layout(self.page, self.lang)
        self.view.setdefault("pool_focus", {})[mode] = "cancel" if self.touch else "escape"
        self.view.pop("pool_dialog")
        self.view.pop("pool_step")

    async def filtered_pools(self):
        (path, name), (other, _) = self.records.items()
        field = self.page.locator("main .daily-search").get_by_role("searchbox")
        await field.fill(name)
        await expect(self.link(path)).to_be_visible()
        await expect(self.link(other)).to_have_count(0)
        await self.pool_form("new", "")
        await expect(field).to_have_value(name)
        await expect(self.link(path)).to_be_visible()
        await expect(self.link(other)).to_have_count(0)
        await field.fill("")
        await self.listing()

    async def navigate(self):
        if self.touch:
            await press(self.trigger, True)
        await press(self.rail.locator(f'a[href="{self.target}"]'), self.touch)
        await expect(self.page).to_have_url(self.web + self.target)
        if self.touch:
            await expect(self.rail).to_be_hidden()
        await expect(self.heading).to_have_text(self.target_title)
        await layout(self.page, self.lang)
        self.done("navigation")
        await self.page.go_back()
        await self.listing()
        self.done("return")

    async def detail(self):
        path, label = next(iter(self.records.items()))
        await press(self.link(path), self.touch)
        await expect(self.page).to_have_url(self.web + path)
        if self.slug == "kadr":
            await self.page.wait_for_function("""name => [...document.querySelectorAll("main input")]
                .some(input => input.getClientRects().length && input.value === name)""", arg=label)
        else:
            await expect(self.heading).to_have_text(label)
            if self.slug == "ahanroba":
                await self.pool_form("edit", label)
                await expect(self.heading).to_have_text(label)
        await layout(self.page, self.lang)
        self.done("detail")
        await self.page.go_back()
        await self.listing()
        self.done("back")


async def failure_state(page):
    return await page.evaluate("""() => {
        const count = selector => [...document.querySelectorAll(selector)].filter(node =>
            node.getClientRects().length && getComputedStyle(node).visibility === "visible"
        ).length;
        return {
            persian: document.documentElement.lang === "fa",
            rtl: document.documentElement.dir === "rtl",
            overflow: document.documentElement.scrollWidth > innerWidth + 1,
            titles: count("main h1"),
            list_links: count("main a[href]"),
            nav_links: count("aside a[href], [role=dialog] nav a[href]"),
            current: count('a[aria-current="page"]'),
            dialogs: count('dialog[open], [role=dialog]'),
            searches: count('input[type=search], [role=combobox]'),
            selections: count('[role=option][aria-selected=true]'),
            pins: count("button[data-pin]"),
            selected_pins: count('button[data-pin][aria-pressed=true], button[data-pin][aria-current=step]'),
            focus_in_dialog: Boolean(document.activeElement?.closest('dialog[open], [role=dialog]')),
        };
    }""")


async def visit(browser, slug, core, owner, web, auth, rows, unchanged, lang, width):
    touch = width == 375
    view = {
        "key": f"{lang}-{width}", "touch": touch, "passed": False, "verified": [],
        "blocked": 0, "page_errors": 0, "http_errors": 0, "redirects": 0, "other_redirects": 0,
    }
    receipt.checkpoint(slug, view)
    context = await browser.new_context(
        locale="fa-IR" if lang == "fa" else "en-GB", timezone_id="Asia/Tehran",
        viewport={"width": width, "height": 812 if touch else 900}, has_touch=touch,
        reduced_motion="reduce", color_scheme="light", service_workers="block", accept_downloads=False,
    )
    redirects = []
    steps = {
        (web, auth + "/login"): "login",
        (core.base_url, "/oauth/authorize"): "authorize",
        (web, auth + "/callback"): "callback",
    }
    allowed = {web, core.base_url}

    def origin(url):
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"

    async def local_reads(route):
        request = route.request
        if origin(request.url) not in allowed or request.method not in ("GET", "HEAD"):
            view["blocked"] += 1
            await route.abort()
        else:
            await route.continue_()

    def observe(response):
        req = response.request
        if origin(req.url) not in allowed or response.status >= 400:
            view["http_errors"] += 1
            view["last_status"] = response.status
        step = steps.get((origin(req.url), urlsplit(req.url).path))
        if req.is_navigation_request() and response.status in (301, 302, 303, 307, 308):
            if step:
                redirects.append(step)
                view["redirects"] = len(redirects)
            else:
                view["other_redirects"] += 1

    def page_error(_error):
        view["page_errors"] += 1

    page = None
    try:
        await context.route("**/*", local_reads)
        await context.add_cookies([
            {"name": name, "value": value, "url": core.base_url}
            for name, value in owner.browser.cookies.items()
        ])
        page = await context.new_page()
        page.set_default_timeout(12_000)
        page.on("pageerror", page_error)
        context.on("response", observe)
        panel = Panel(slug, page, view, web, lang, rows)
        query = {"next": panel.list_path, "locale": lang} if slug == "ahanroba" else {
            "returnTo": panel.list_path,
        }
        login = web + auth + "/login?" + urlencode(query)
        result = await page.goto(login, wait_until="domcontentloaded")
        assert result is not None and result.status == 200
        await expect(page).to_have_url(web + panel.list_path)
        assert redirects == ["login", "authorize", "callback"]
        panel.done("sign-in")
        await panel.listing()
        view["records"] = len(panel.records)
        panel.done("list")
        await panel.sidebar()
        await panel.palette()
        await panel.scene()
        if slug == "ahanroba":
            await panel.filtered_pools()
        await panel.navigate()
        await panel.detail()
        assert len(context.pages) == 1 and redirects == ["login", "authorize", "callback"]
        assert view["blocked"] == view["http_errors"] == view["page_errors"] == 0
    except Exception as exc:
        view["stopped_at"] = receipt.STEPS[len(view["verified"])]
        view["reason"] = (
            "timeout" if isinstance(exc, PlaywrightTimeout)
            else "redirect-loop" if "ERR_TOO_MANY_REDIRECTS" in str(exc)
            else "navigation-network-error" if "net::ERR_" in str(exc)
            else "ambiguous-control" if "strict mode violation" in str(exc)
            else "assertion" if isinstance(exc, AssertionError)
            else "view-error"
        )
        lines = []
        frame = exc.__traceback__
        while frame:
            if frame.tb_frame.f_code.co_filename == __file__:
                lines.append(frame.tb_lineno)
            frame = frame.tb_next
        view["lines"] = lines
        if page:
            with suppress(Exception):
                view["at_failure"] = await asyncio.wait_for(failure_state(page), timeout=2)
    finally:
        await context.close()
        receipt.checkpoint(slug, view)

    # Even a failed view must leave the original API state intact. A persistence
    # failure stops this product before another context can use the same data.
    await unchanged()
    if "stopped_at" not in view and view["blocked"] == view["http_errors"] == view["page_errors"] == 0:
        panel.done("unchanged")
        view["passed"] = True
    receipt.checkpoint(slug, view)
    return view["passed"]


async def run_matrix(slug, core, owner, web, auth, rows, unchanged):
    results = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            executable_path="/usr/bin/chromium", headless=True,
            args=["--disable-background-networking", "--disable-component-update"],
        )
        try:
            for lang, width in receipt.VIEWS:
                results.append(await visit(
                    browser, slug, core, owner, web, auth, rows, unchanged, lang, width,
                ))
        finally:
            await browser.close()
    return all(results)

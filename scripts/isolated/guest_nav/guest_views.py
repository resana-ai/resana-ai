"""Physical keyboard and touch navigation through each participant's own practice."""

import asyncio
import json
from pathlib import Path
import re
import traceback
from urllib.parse import urlencode, urlsplit

from playwright.async_api import TimeoutError as BrowserTimeout, async_playwright, expect

import receipt

TEXT = re.compile(r"\S")
PANEL = 'figure[data-size="panel"]:visible'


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
    if not mobile:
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


class Journey:
    def __init__(self, product, repo, web, side, page, view, lang, width):
        self.product = product
        self.web = web
        self.side = side
        self.page = page
        self.view = view
        self.lang = lang
        self.mobile = width == 375
        self.prefix = "/en" if lang == "en" else ""

        def messages(app):
            return json.loads((repo / f"apps/{app}/src/i18n/messages/{lang}.json").read_bytes())

        self.labels = messages("web")
        self.copy = messages("player" if product == "tavan" else "room")

    def step(self, name):
        steps = receipt.STEPS[self.product]
        if self.view["step"]:
            self.view["verified"].append(self.view["step"])
        assert name == (*steps, "complete")[len(self.view["verified"])]
        self.view["step"] = name
        receipt.checkpoint(self.product, self.view)

    async def layout(self, title=None):
        page = self.page
        await expect(page.locator("html")).to_have_attribute("lang", self.lang)
        await expect(page.locator("html")).to_have_attribute("dir", "rtl" if self.lang == "fa" else "ltr")
        if title is not None:
            await expect(page.get_by_role("heading", level=1, name=title, exact=True)).to_be_visible(timeout=16000)
        await settle(page)

    async def action(self, control, *, key="Enter", icon=False, menu=False):
        await expect(control).to_be_enabled()
        await expect(control).to_have_accessible_name(TEXT)
        if icon:
            await expect(control.locator('svg[aria-hidden="true"]:visible').first).to_be_visible()
            self.view["icons"] += 1
        if self.mobile:
            await control.tap()
        else:
            await travel(self.page, control, menu=menu)
            assert await control.evaluate("""el => {
                const r = el.getBoundingClientRect()
                return r.width > 0 && r.left >= -1 && r.right <= innerWidth + 1
            }""")
            await self.page.keyboard.press(key)
        self.view["actions"] += 1

    async def choose(self, field, value):
        await expect(field).to_be_enabled()
        await expect(field).to_have_accessible_name(TEXT)
        if self.mobile:
            # Chromium's native chooser lives outside the page. Tap the actual
            # select, then use Playwright's native option-selection primitive.
            await field.tap()
            await field.select_option(value=value)
        else:
            await travel(self.page, field)
            options = await field.locator("option").evaluate_all("list => list.map(o=>o.value)")
            index = options.index(value)
            key = "Home" if index == 0 else "End" if index == len(options) - 1 else None
            if key:
                await self.page.keyboard.press(key)
            else:
                before = options.index(await field.input_value())
                for _ in range(abs(index - before)):
                    await self.page.keyboard.press("ArrowDown" if index > before else "ArrowUp")
        await expect(field).to_have_value(value)
        self.view["actions"] += 1

    async def type_text(self, field, text):
        await expect(field).to_be_editable()
        await expect(field).to_have_accessible_name(TEXT)
        if self.mobile:
            await field.tap()
        else:
            await travel(self.page, field)
        await expect(field).to_be_focused()
        await self.page.keyboard.press("Control+a")
        await self.page.keyboard.insert_text(text)
        await expect(field).to_have_value(text)
        self.view["actions"] += 1

    async def panel(self):
        self.step("pins")
        page = self.page
        origin = self.web + self.prefix + receipt.PANELS[self.product]
        await expect(page).to_have_url(origin)
        panel = page.locator("main:visible").locator(PANEL)
        names = await pins(page, panel, self.mobile, self.lang, self.view)
        self.step("captions")
        for index in (1, 0):
            link = panel.locator(".iso-routes a[href]").nth(index)
            route = receipt.ROUTES[self.product][index]
            href = self.prefix + route
            await expect(link).to_have_attribute("href", href)
            await expect(link).to_have_accessible_name(names[index])
            await self.action(link, icon=True)
            await expect(page).to_have_url(self.web + href, timeout=18000)
            if route.endswith("#rehearsal"):
                await self.rehearsal()
            else:
                namespace = "catalog" if route == "/tests" else "progress"
                await self.layout(self.labels[namespace]["title"])
            self.view["destinations"] += 1
            await page.go_back(wait_until="domcontentloaded")
            await expect(page).to_have_url(origin)
            await expect(panel.locator("svg[data-live]")).to_be_visible()
            await self.layout()

    async def rehearsal(self):
        area = self.page.locator("#rehearsal")
        display = area.locator("output")
        await expect(display).to_have_text("02:00")
        play = area.get_by_role("button", name="Start" if self.lang == "en" else "شروع", exact=True)
        await self.action(play, icon=True)
        await expect(display).to_have_text(re.compile(r"01:[0-5][0-9]"))
        pause = area.get_by_role("button", name="Pause" if self.lang == "en" else "مکث", exact=True)
        await self.action(pause, icon=True)
        await self.action(area.get_by_role(
            "button", name="Reset timer" if self.lang == "en" else "تنظیم دوباره زمان", exact=True,
        ), icon=True)
        await expect(display).to_have_text("02:00")
        await expect(play).to_be_visible()
        await self.layout()


def permitted(request, product, issuer, web, side, locale):
    parsed = urlsplit(request.url)
    host = parsed.scheme + "://" + parsed.netloc
    path = parsed.path
    if host not in {issuer, web, side}:
        return False
    if any(word in path for word in ("/recording", "/async-answers", "/audio", "/livekit", "/copilot", "/assist")):
        return False
    if request.method in {"GET", "HEAD"}:
        return True
    if host == web:
        action = receipt.START["tavan"] if product == "tavan" else "/practice/tpl_general"
        return request.method == "POST" and path == locale + action
    if host != side:
        return False
    if product == "tavan":
        if request.method == "POST":
            return path == "/api/session" or bool(re.fullmatch(
                r"/api/tv/v1/attempts/[^/]+/(heartbeat|events|submit|accommodations)", path,
            ))
        return request.method == "PUT" and bool(re.fullmatch(
            r"/api/tv/v1/attempts/[^/]+/(responses|marks)/[^/]+", path,
        ))
    if request.method == "PUT":
        return bool(re.fullmatch(r"/api/v1/sessions/[^/]+/draft", path))
    if request.method == "POST":
        if path.endswith("/join"):
            return request.post_data_json["mode"] == "text"
        if path.endswith("/consents"):
            return request.post_data_json["recording"] is False
        return bool(re.fullmatch(
            r"/api/v1/(room/[^/]+/(accommodations|network-check)|sessions/[^/]+/(heartbeat|text-turns))", path,
        ))
    return False


async def device(browser, product, repo, issuer, web, side, db, actor, lang, width):
    from assessment import take_assessment
    from interview import interview

    view = {
        "key": f"{lang}-{width}", "step": "", "verified": [],
        "callbacks": 0, "launches": 0, "records": 0, "blocked": 0,
        "http_errors": 0, "page_errors": 0, "pins": 0, "destinations": 0,
        "actions": 0, "icons": 0,
    }
    context = await browser.new_context(
        viewport={"width": width, "height": 844 if width == 375 else 900},
        has_touch=width == 375, color_scheme="dark", reduced_motion="reduce",
        locale="fa-IR" if lang == "fa" else "en-US", timezone_id="Asia/Tehran",
        permissions=[], service_workers="block",
    )
    page = await context.new_page()
    page.set_default_timeout(12000)
    page.set_default_navigation_timeout(22000)
    journey = Journey(product, repo, web, side, page, view, lang, width)

    async def guard(route):
        if permitted(route.request, product, issuer, web, side, journey.prefix):
            return await route.continue_()
        view["blocked"] += 1
        await route.abort()

    def observe(response):
        req = response.request
        path = urlsplit(response.url).path
        if req.resource_type == "document" and response.url.startswith(web + "/api/auth/callback"):
            view["callbacks"] += 1
        if req.resource_type == "document" or req.method in ("POST", "PUT") or (
            response.url.startswith(side + "/api/") and req.method == "GET"
        ):
            if response.status >= 400:
                view["http_errors"] += 1
                view["last_status"] = response.status
                view["last_request"] = req.method
                view["failed_step"] = view["step"]
        if req.method == "POST" and response.url.startswith(web + "/") and response.ok:
            view["launches"] += 1
        if not (response.ok and response.url.startswith(side + "/")):
            return
        if req.method == "PUT" and "/responses/" in path:
            increment("saves")
        if req.method == "POST":
            if path.endswith("/text-turns"):
                if req.post_data_json["kind"] == "answer":
                    increment("answers")
                if req.post_data_json["kind"] == "repeat":
                    increment("repeats")
            for suffix, counter in (
                ("/submit", "submits"), ("/join", "joins"),
                ("/consents", "disclosures"), ("/api/session", "exchanges"),
            ):
                if path.endswith(suffix):
                    increment(counter)

    def increment(name):
        view[name] = view.get(name, 0) + 1

    try:
        journey.step("signin")
        await context.add_cookies([
            {"name": k, "value": v, "url": issuer, "httpOnly": True, "sameSite": "Lax"}
            for k, v in actor.browser.cookies.items()
        ])
        await context.route("**/*", guard)
        page.on("response", observe)
        page.on("pageerror", lambda _: increment("page_errors"))
        async with asyncio.timeout(165):
            path = journey.prefix + receipt.START[product]
            response = await page.goto(web + "/api/auth/login?" + urlencode({"returnTo": path}))
            assert response.ok and view["callbacks"] == 1
            await expect(page).to_have_url(web + path)
            await expect(page.get_by_role("heading", level=1).first).to_be_visible()
            await journey.layout()
            exercise = take_assessment if product == "tavan" else interview
            await exercise(journey, db, actor.user_id)
            journey.step("complete")
            if not view.get("entry_locale_match"):
                view["error"] = "handoff-language"
                return
            assert receipt.completed_view(product, view)
    except Exception as exc:
        view["error"] = "timeout" if isinstance(exc, (BrowserTimeout, TimeoutError)) else "check"
        view["locations"] = [
            f"{Path(f.filename).stem}:{f.lineno}" for f in traceback.extract_tb(exc.__traceback__)
            if Path(f.filename).stem in {"guest_views", "assessment", "interview"}
        ][-4:]
        try:
            view["diagnostics"] = await page.evaluate("""() => ({
              headings: document.querySelectorAll('h1').length, alerts: document.querySelectorAll('[role=alert]').length,
              dialogs: document.querySelectorAll('[role=dialog],[role=alertdialog]').length,
              rtl: document.dir === 'rtl' || document.documentElement.dir === 'rtl',
              overflow: document.documentElement.scrollWidth > innerWidth + 1
            })""")
        except Exception:
            view["diagnostics"] = {"unavailable": True}
    finally:
        await context.close()
        receipt.checkpoint(product, view)


async def exercise_devices(product, repo, issuer, web, side, db, participant):
    async with async_playwright() as engine:
        browser = await engine.chromium.launch(
            executable_path="/usr/bin/chromium", headless=True,
            args=["--disable-background-networking", "--disable-dev-shm-usage", "--disable-gpu",
                  "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1"],
        )
        try:
            for index, (lang, width) in enumerate(receipt.DEVICES):
                # All four applicants share the same loopback address. Let the
                # previous interview's 60-second room quota expire between them.
                if product == "sohbat" and index:
                    await asyncio.sleep(61)
                async with participant() as actor:
                    await device(browser, product, repo, issuer, web, side, db, actor, lang, width)
        finally:
            await browser.close()

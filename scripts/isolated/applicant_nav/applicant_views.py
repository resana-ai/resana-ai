"""Fresh Chromium contexts. Only the ordinary portal sign-in may submit a form."""

import asyncio
from contextlib import suppress
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import async_playwright, expect

import receipt


def messages(slug, lang):
    app = Path("/work/src") / slug / "apps" / receipt.APP[slug]
    return json.loads((app / f"src/i18n/messages/{lang}.json").read_bytes())


async def layout(page, lang):
    root = page.locator("html")
    await expect(root).to_have_attribute("lang", lang)
    await expect(root).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
    await page.evaluate("() => document.fonts.ready.then(() => true)")
    assert await page.evaluate("""() => matchMedia('(prefers-reduced-motion: reduce)').matches
        && document.documentElement.scrollWidth <= innerWidth + 1""")


async def fits(control, size=0):
    await expect(control).to_be_visible()
    assert await control.evaluate("""(el, size) => {
        const b = el.getBoundingClientRect();
        return b.left >= -1 && b.right <= innerWidth + 1 && b.width >= size - .5
            && b.height >= size - .5 && el.scrollWidth <= el.clientWidth + 1;
    }""", size)


async def reduced(control):
    assert await control.evaluate("""el => {
        const style = getComputedStyle(el);
        return [style.animationDuration, style.transitionDuration].every(value =>
            value.split(',').every(part => parseFloat(part) * (part.endsWith('ms') ? 1 : 1000) <= 1));
    }""")


async def tab_to(page, control):
    await expect(control).to_be_visible()
    for _ in range(40):
        if await control.evaluate("el => document.activeElement === el"):
            return
        await page.keyboard.press("Tab")
    raise AssertionError("unreachable control")


async def activate(control, touch):
    await expect(control).to_be_visible()
    if touch:
        await control.tap()
    else:
        await control.focus()
        await expect(control).to_be_focused()
        await control.press("Enter")


async def disclosure(details, title, answer, touch):
    summary = details.locator("summary")
    await expect(summary).to_have_text(title)
    content = details.get_by_text(answer, exact=True)
    await expect(content).to_have_count(1)
    await expect(content).to_be_hidden()
    await activate(summary, touch)
    await expect(content).to_be_visible()
    await activate(summary, touch)
    await expect(content).to_be_hidden()


async def local_time(element, day, fa):
    await expect(element).to_be_visible()
    await expect(element).to_have_attribute("datetime", re.compile("^" + day + "T"))
    # A Playwright pattern is evaluated as JavaScript, whose digit shorthand is ASCII only.
    # Derive the local clock from the machine-readable instant and check its visible digits.
    clock = await element.evaluate("""el => {
        const fmt = new Intl.DateTimeFormat('en-US-u-nu-latn', {
            timeZone: 'Asia/Tehran', hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
        });
        return fmt.format(new Date(el.dateTime));
    }""")
    assert re.fullmatch(r"[0-9]{2}:[0-9]{2}", clock)
    if fa:
        clock = clock.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
    # A short time can omit the leading zero on a single-digit hour.
    await expect(element).to_contain_text(re.compile(
        r"(?:^|[^0-9۰-۹])" + ("[0۰]?" + clock[1:] if clock[0] in "0۰" else clock) + r"(?:$|[^0-9۰-۹])"
    ))


async def portal(page, web, core, person, lang, touch, view, done):
    fa = lang == "fa"
    base = web + "/welcome"
    prefix = "" if fa else "/en"
    menu = messages("pazir", lang)
    home = re.compile(re.escape(base + prefix) + r"/?$")
    login = base + "/api/auth/login?" + urlencode({"returnTo": prefix or "/"})
    response = await page.goto(login, wait_until="domcontentloaded")
    assert response and response.status == 200
    assert page.url.startswith(core + "/signin?")
    form = page.locator('form[action="/signin"]')
    email, password = person["login"]
    await form.locator('input[name="email"]').fill(email)
    await form.locator('input[name="password"]').fill(password)
    await activate(form.locator('button[type="submit"]'), touch)
    await expect(page).to_have_url(home, timeout=20_000)
    assert view["redirects"] == ["login", "authorize", "signin", "authorize", "callback"]
    assert view["sign_in_posts"] == 1
    heading = page.locator("main h1:visible")
    await expect(heading).to_contain_text(person["name"])
    await layout(page, lang)
    done("sign-in")

    bar = page.get_by_role("progressbar")
    progress = str(person["progress"])
    display = progress.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")) if fa else progress
    await expect(bar).to_have_accessible_name(menu["home"]["progress"].replace("{value}", display))
    await expect(bar).to_have_attribute("aria-valuenow", progress)
    checklist = page.locator('section[aria-labelledby="first-day-title"]')
    await expect(checklist.locator("h3")).to_have_text(
        "مطالعه راهنمای استودیو" if fa else "Read the studio handbook"
    )
    await expect(checklist.get_by_role("status")).to_contain_text("۱" if fa else "1")
    await expect(checklist.locator("time")).to_have_attribute("datetime", person["start"])
    await expect(checklist.get_by_role("button", name="ثبت انجام کار" if fa else "Mark as done")).to_be_enabled()
    nav = page.get_by_role("navigation", name=menu["shell"]["navigation"])
    await expect(nav.get_by_role("link")).to_have_count(5)
    for key in ("home", "contract", "documents", "firstWeek", "team"):
        link = nav.get_by_role("link", name=menu["shell"][key])
        await fits(link, 44)
        await expect(link.locator("span.truncate")).to_have_text(menu["shell"][key])
        await fits(link.locator("span.truncate"))
    await expect(nav.locator('[aria-current="page"]')).to_contain_text(menu["shell"]["home"])
    done("checklist")

    trigger = page.locator("header").get_by_role("button", name="زبان" if fa else "Language", exact=True)
    await expect(trigger).to_be_enabled()
    if not touch:
        await tab_to(page, trigger)
    await activate(trigger, touch)
    popup = page.get_by_role("menu")
    await expect(popup.get_by_role("menuitem")).to_have_count(2)
    await reduced(popup)
    await expect(popup.locator('a[lang="' + lang + '"]')).to_have_attribute("aria-disabled", "true")
    other = popup.get_by_role("menuitem", name="English" if fa else "فارسی")
    await expect(other).to_have_attribute("href", "/welcome/en" if fa else "/welcome")
    await page.keyboard.press("End")
    await expect(other).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(popup).to_be_hidden()
    await expect(trigger).to_be_focused()
    done("language-menu")

    async def visit_tab(name, path):
        link = nav.get_by_role("link", name=menu["shell"][name])
        await activate(link, touch)
        await expect(page).to_have_url(base + prefix + path if path else home)
        await expect(link).to_have_attribute("aria-current", "page")
        if path:
            await expect(heading).to_have_text(menu[name]["title"])
        else:
            await expect(heading).to_contain_text(person["name"])
        await layout(page, lang)

    await visit_tab("contract", "/contract")
    article = page.get_by_role("article", name=menu["contract"]["title"])
    await expect(article).to_contain_text(person["text"])
    await expect(page.get_by_text(menu["contract"]["status"]["sent"], exact=True)).to_be_visible()
    done("contract")

    request = page.get_by_role("button", name=menu["contract"]["requestChange"], exact=True)
    await activate(request, touch)
    title = menu["contract"]["requestChangeTitle"]
    dialog = page.get_by_role("alertdialog", name=title)
    await fits(dialog)
    await reduced(dialog)
    back = dialog.get_by_role("button", name=menu["common"]["back"], exact=True)
    confirm = dialog.get_by_role("button", name=menu["common"]["continue"], exact=True)
    await expect(back).to_be_focused()
    await expect(confirm).to_be_disabled()
    draft = dialog.get_by_role("textbox", name=title)
    if not touch:
        await page.keyboard.press("Shift+Tab")
        await expect(draft).to_be_focused()
    else:
        await draft.tap()
    await draft.fill("نام استودیو را بررسی کنید" if fa else "Please check the studio name.")
    await expect(confirm).to_be_enabled()
    if touch:
        await back.tap()
    else:
        await page.keyboard.press("Escape")
    await expect(dialog).to_be_hidden()
    await expect(request).to_be_focused()
    await expect(page.get_by_text(menu["contract"]["status"]["sent"], exact=True)).to_be_visible()
    done("cancel-correction")

    await visit_tab("documents", "/documents")
    await expect(page.get_by_text("عکس کارت" if fa else "Badge photo", exact=True)).to_be_visible()
    await expect(page.get_by_text(menu["documents"]["status"]["requested"], exact=True)).to_be_visible()
    done("documents")
    await disclosure(page.locator("main details"), menu["common"]["why"], person["why"], touch)
    done("explanation")

    await visit_tab("firstWeek", "/first-week")
    row = page.locator('[data-slot="timeline"] li')
    await expect(row).to_have_count(1)
    await expect(row).to_contain_text(person["agenda"])
    await expect(row).to_contain_text(person["place"])
    await local_time(row.locator("time"), person["start"], fa)
    done("first-week")
    await visit_tab("home", "")
    await expect(checklist.get_by_role("status")).to_contain_text("۱" if fa else "1")
    done("return")


def return_state(url, web, root):
    parts = urlsplit(url)
    return {
        "same_origin": f"{parts.scheme}://{parts.netloc}" == web,
        "listing_path": parts.path == root,
        "query": "populated" if parts.query else "empty" if "?" in url.partition("#")[0] else "absent",
        "fragment": "jobs" if parts.fragment == "jobs" else "other" if parts.fragment else "absent",
    }


async def careers(page, web, jobs, lang, touch, view, done):
    fa = lang == "fa"
    site = "/c/juniper"
    root = ("/fa" if fa else "") + site
    copy = messages("kadr", lang)
    response = await page.goto(web + root, wait_until="domcontentloaded")
    assert response and response.status == 200
    heading = page.locator("main h1")
    await expect(heading).to_have_text("فروشگاه بهتری بسازیم" if fa else "Build a better store")
    await layout(page, lang)
    section = page.locator("section#jobs")
    cards = section.locator("ul > li a")
    city = section.get_by_role("combobox", name=copy["site"]["city"])
    department = section.get_by_role("combobox", name=copy["site"]["department"])
    submit = section.get_by_role("button", name=copy["site"]["apply"], exact=True)
    clear = section.get_by_role("link", name=copy["site"]["clear"], exact=True)

    def title(job, current):
        return jobs[job]["title" if current == "fa" else "title_en"]

    async def listing(current, expected):
        await expect(cards).to_have_count(len(expected))
        for job in expected:
            card = section.get_by_role("link", name=re.compile(re.escape(title(job, current))))
            await fits(card, 44)
            await expect(card.locator("h3")).to_have_text(title(job, current))
            await expect(card).to_contain_text(jobs[job]["city"])
            await expect(card).to_contain_text(jobs[job]["department"])
            await reduced(card)

    async def choose_first(field, value):
        await fits(field, 44)
        if touch:
            # Chromium automates the native picker through the select API.
            await field.select_option(value=value)
        else:
            await tab_to(page, field)
            await field.press("Home")
            await field.press("ArrowDown")
        await expect(field).to_have_value(value)
        await activate(submit, touch)

    await expect(section.locator("h2")).to_have_text(copy["site"]["openRoles"])
    await listing(lang, jobs)
    await fits(submit, 44)
    await expect(page.locator("header").get_by_role("link", name=copy["common"]["trackApplication"])).to_be_visible()
    done("openings")

    await disclosure(
        page.locator('section[aria-labelledby="faq"] details'),
        "چطور با تیم آشنا شوم؟" if fa else "How do I meet the team?",
        "به بازدید استودیو بیایید." if fa else "Join a studio visit.",
        touch,
    )
    done("faq")

    await choose_first(city, "Karaj")
    await listing(lang, ("designer",))
    await expect(city).to_have_value("Karaj")
    assert parse_qs(urlsplit(page.url).query) == {"city": ["Karaj"]}
    done("city")

    other = "en" if fa else "fa"
    for before, after in ((lang, other), (other, lang)):
        label = messages("kadr", before)["common"]["languageLabel"]
        switch = page.locator("header").get_by_role("link", name=label, exact=True)
        await expect(switch).to_have_attribute("hreflang", after)
        await activate(switch, touch)
        await expect(page.locator("html")).to_have_attribute("lang", after)
        await listing(after, ("designer",))
        await layout(page, after)
        current = urlsplit(page.url)
        assert current.path == ("/fa" if after == "fa" else "") + site
        assert parse_qs(current.query) == {"city": ["Karaj"]}
        await expect(section.locator('select[name="city"]')).to_have_value("Karaj")
    done("switch-languages")

    await choose_first(department, "Sales")
    await expect(section.get_by_text(copy["site"]["noMatches"], exact=True)).to_be_visible()
    await expect(cards).to_have_count(0)
    await expect(city).to_have_value("Karaj")
    await expect(department).to_have_value("Sales")
    assert parse_qs(urlsplit(page.url).query) == {"city": ["Karaj"], "department": ["Sales"]}
    done("empty")

    await activate(clear, touch)
    await listing(lang, jobs)
    await expect(city).to_have_value("")
    await expect(department).to_have_value("")
    await expect(clear).to_have_count(0)
    assert not urlsplit(page.url).query
    done("reset")

    item = "analyst" if touch else "designer"
    vacancy = root + "/jobs/" + item
    link = section.get_by_role("link", name=re.compile(re.escape(title(item, lang))))
    await expect(link).to_have_attribute("href", vacancy)
    await activate(link, touch)
    await expect(page).to_have_url(web + vacancy)
    await expect(heading).to_have_text(title(item, lang))
    details = page.locator("article aside dl")
    await expect(details).to_contain_text(jobs[item]["city"])
    await expect(details).to_contain_text(jobs[item]["department"])
    await expect(page.locator("article .prose-job")).to_have_text(re.compile(r"\S"))
    await layout(page, lang)
    done("vacancy")

    destination = page.locator("article").get_by_role("link", name=copy["job"]["applyNow"], exact=True)
    await expect(destination).to_have_count(2 if touch else 1)
    for target in await destination.all():
        await expect(target).to_have_attribute("href", vacancy + "/apply")
        await fits(target, 44)
    done("apply-destination")
    back = page.locator("article").get_by_role("link", name=copy["common"]["allJobs"], exact=True)
    href = await back.get_attribute("href")
    assert href
    target = urljoin(page.url, href)
    view["return_link"] = return_state(target, web, root)
    await activate(back, touch)
    expected = urlsplit(web + root + "#jobs")
    try:
        await listing(lang, jobs)
        await layout(page, lang)
        # Clearing filters uses ?#jobs. Both spellings carry an empty query.
        await expect(page).to_have_url(re.compile("^" + re.escape(web + root) + r"\??#jobs$"))
        await expect(section.locator("h2")).to_be_in_viewport()
    finally:
        view["returned"] = return_state(page.url, web, root)
        view["jobs_in_view"] = await section.locator("h2").evaluate("""el => {
            const b = el.getBoundingClientRect();
            return b.bottom > 0 && b.top < innerHeight;
        }""", timeout=1200) if await section.locator("h2").count() == 1 else False
    assert urlsplit(target) == urlsplit(page.url) == expected
    done("return")


def careers_request(request, path):
    language = "fa" if path.startswith("/fa/") else "en"
    plain = path.removeprefix("/fa").removeprefix("/en").rstrip("/")
    if plain == "/c/juniper":
        screen = "list"
    elif re.fullmatch(r"/c/juniper/jobs/(?:designer|analyst)(?:/apply)?", plain):
        screen = "apply" if plain.endswith("/apply") else "vacancy"
    elif plain == "/p":
        screen = "tracking"
    elif path.startswith("/_next/"):
        screen = "asset"
    else:
        screen = "other"
    headers = request.headers
    if "next-router-prefetch" in headers or headers.get("purpose") == "prefetch":
        kind = "prefetch"
    elif "next-router-segment-prefetch" in headers:
        kind = "segment"
    elif "rsc" in headers or "_rsc" in parse_qs(urlsplit(request.url).query):
        kind = "rsc"
    elif request.is_navigation_request():
        kind = "document"
    else:
        kind = "resource"
    return f"{language}-{screen}-{kind}"


async def visit(browser, slug, core, web, case, unchanged, lang, width):
    touch = width == 375
    view = {
        "key": f"{lang}-{width}", "touch": touch, "passed": False, "verified": [],
        "blocked": 0, "http_errors": 0, "page_errors": 0, "redirects": [], "sign_in_posts": 0,
    }

    def done(name):
        assert name == receipt.STEPS[slug][len(view["verified"])]
        view["verified"].append(name)
        receipt.checkpoint(slug, view)

    receipt.checkpoint(slug, view)
    context = await browser.new_context(
        locale="fa-IR" if lang == "fa" else "en-GB", timezone_id="Asia/Tehran",
        viewport={"width": width, "height": 812 if touch else 900}, has_touch=touch,
        reduced_motion="reduce", color_scheme="light", service_workers="block", accept_downloads=False,
    )
    routes = {
        (web, "/welcome/api/auth/login"): "login",
        (core, "/oauth/authorize"): "authorize",
        (core, "/signin"): "signin",
        (web, "/welcome/api/auth/callback"): "callback",
    }
    allowed = {web, core} if slug == "pazir" else {web}

    def target(url):
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}", parts.path

    async def local_only(route):
        req = route.request
        origin, path = target(req.url)
        if origin in allowed and req.method in ("GET", "HEAD"):
            await route.continue_()
        elif (slug == "pazir" and origin == core and path == "/signin" and req.method == "POST"
              and req.is_navigation_request() and view["sign_in_posts"] == 0):
            view["sign_in_posts"] += 1
            await route.continue_()
        else:
            view["blocked"] += 1
            await route.abort()

    def observe(response):
        req = response.request
        origin, path = target(req.url)
        if origin not in allowed or response.status >= 400:
            view["http_errors"] += 1
            view["last_status"] = response.status
            view["resource"] = req.resource_type
            if slug == "kadr":
                bucket = careers_request(req, path) + "-" + str(response.status)
                counts = view.setdefault("failure_counts", {})
                counts[bucket] = counts.get(bucket, 0) + 1
                view.setdefault("first_failed_step", receipt.STEPS[slug][len(view["verified"])])
        if req.is_navigation_request() and response.status in (301, 302, 303, 307, 308):
            label = routes.get((origin, path))
            if label:
                view["redirects"].append(label)

    def page_error(_error):
        view["page_errors"] += 1

    page = None
    try:
        await context.route("**/*", local_only)
        context.on("response", observe)
        page = await context.new_page()
        page.set_default_timeout(12_000)
        page.on("pageerror", page_error)
        if slug == "pazir":
            await portal(page, web, core, case, lang, touch, view, done)
        else:
            await careers(page, web, case, lang, touch, view, done)
        assert len(context.pages) == 1
        assert view["blocked"] == view["http_errors"] == view["page_errors"] == 0
    except Exception as exc:
        view["stopped_at"] = receipt.STEPS[slug][len(view["verified"])]
        view["reason"] = (
            "timeout" if isinstance(exc, PlaywrightTimeout)
            else "redirect-loop" if "ERR_TOO_MANY_REDIRECTS" in str(exc)
            else "navigation-network-error" if "net::ERR_" in str(exc)
            else "ambiguous-control" if "strict mode violation" in str(exc)
            else "assertion" if isinstance(exc, AssertionError)
            else "view-error"
        )
        view["lines"] = []
        tb = exc.__traceback__
        while tb:
            if tb.tb_frame.f_code.co_filename == __file__:
                view["lines"].append(tb.tb_lineno)
            tb = tb.tb_next
        if page:
            with suppress(Exception):
                view["at_failure"] = await asyncio.wait_for(page.evaluate("""() => ({
                    headings: document.querySelectorAll("main h1").length,
                    tabs: document.querySelectorAll("nav a").length,
                    dialogs: document.querySelectorAll('[role="alertdialog"]').length,
                    jobs: document.querySelectorAll("#jobs li a").length,
                    overflow: Math.max(0, document.documentElement.scrollWidth - innerWidth)
                })"""), timeout=2)
    finally:
        await context.close()
        receipt.checkpoint(slug, view)

    await unchanged()
    if "stopped_at" not in view and view["blocked"] == view["http_errors"] == view["page_errors"] == 0:
        done("unchanged")
        view["passed"] = True
    receipt.checkpoint(slug, view)
    return view["passed"]


async def run_matrix(slug, core, web, cases, unchanged):
    results = []
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            executable_path="/usr/bin/chromium", headless=True,
            args=["--disable-background-networking", "--disable-component-update"],
        )
        try:
            for (lang, width), case in zip(receipt.VIEWS, cases, strict=True):
                results.append(await visit(browser, slug, core, web, case, unchanged, lang, width))
        finally:
            await browser.close()
    return all(results)

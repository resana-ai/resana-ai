"""One local candidate journey from employment consent to a reply in the candidate's copy."""

import asyncio
import json
import re
import traceback
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from playwright.async_api import TimeoutError as BrowserTimeout, async_playwright, expect
from sqlalchemy import text

from shared_fixture import API, NOTICE, REPO, WEB, account, application, manifests as manifests, workspace
from shared_nav import MATRIX, NOTICE_STEPS, PERSIAN_YEAR, checkpoint
from shared_views import layout, prefix, press, travel
from tik_candidate import ACCEPTED, BASE, PENDING, choose, invitation, person, target

REVIEW = {"employment": "manual_review", "reference": "declined"}
NOTICES = re.compile(r"(?:/en)?/c/[A-Za-z0-9_-]{10,}/notices/[A-Za-z0-9_-]+")
FORMS = re.compile(r"(?:/en)?/c/[A-Za-z0-9_-]{10,}(?:/checks/[A-Za-z0-9_-]+)?")
PERSIAN = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


async def request_ids(api):
    result = await api.get("/v1/verification-requests")
    assert result.status_code == 200
    return {item["id"] for item in result.json()["items"]}


async def journey(core, api, lang, mobile, row, done, new_page):
    def messages(app):
        return json.loads((REPO / "apps" / app / "src/i18n/messages" / f"{lang}.json").read_bytes())

    labels = messages("portal")
    work = labels["checkInput"]
    invite = labels["invite"]
    notice = labels["notice"]
    web = messages("web")
    email, password = person()
    async with account(core, email, password, "Casey Reid"):
        pass
    before = await request_ids(api)
    path, check, delivery, verify = await invitation(core, api, lang, email)
    request_id, = (await request_ids(api)) - before
    assert path.startswith(prefix(lang) + "/c/")
    page = await new_page()
    main = page.locator("main#main:visible")

    async def screen(url):
        await expect(page).to_have_url(url, timeout=15_000)
        await expect(page.locator("html")).to_have_attribute("lang", lang)
        await expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
        await expect(main).to_be_visible()
        await expect(page.locator("header a[hreflang]")).to_be_visible()
        await layout(page)

    async def use(node):
        await target(node)
        await press(page, node, mobile)

    async def put(node, value, *, secret=False):
        await target(node)
        if mobile:
            await node.tap()
            await node.fill(value)
        else:
            await travel(page, node)
            await page.keyboard.insert_text(value)
        if not secret:
            await expect(node).to_have_value(value)

    async def signin():
        await page.wait_for_url(lambda url: url.startswith(core.base_url + "/signin"))
        form = page.locator('form[action="/signin"]')
        await form.locator("[name=email]").fill(email)
        await form.locator("[name=password]").fill(password)
        await press(page, form.locator("button[type=submit]"), mobile)

    async def submit(name, destination):
        await use(main.get_by_role("button", name=name, exact=True))
        await screen(BASE + destination)

    async def confirm(code, button, destination):
        field = main.get_by_role("textbox", name=labels["code"]["label"], exact=True)
        await put(field, code.translate(PERSIAN) if lang == "fa" else code, secret=True)
        await submit(button, destination)

    response = await page.goto(BASE + path)
    assert response and response.status == 200
    await screen(BASE + path)
    done("invitation")
    await use(main.get_by_role("link", name=invite["signIn"], exact=True))
    await signin()
    await screen(BASE + path)
    done("signin")
    await choose(page, main, labels, mobile, ("agree", "decline"))
    await submit(invite["sendCode"], path + "?step=code")
    await verify(PENDING)
    await confirm(await delivery(), invite["giveConsent"], path + "?done=consent")
    await expect(main.get_by_text(invite["done"]["consent"], exact=True)).to_be_visible()
    grant = await verify(ACCEPTED)
    done("consent")

    # An unknown employer domain leads to manual review. No worker or staff decision is needed.
    detail = path + "/checks/" + check
    await use(main.get_by_role("link", name=invite["giveDetails"], exact=True))
    await screen(BASE + detail)
    await expect(main.get_by_role("heading", name=work["title"]["employment"], level=1)).to_be_visible()
    work_email, _ = person()
    assert work_email != email and work_email.endswith("@resana.test")
    await put(main.get_by_role("textbox", name=work["employer"], exact=True), "Studio North")
    await put(main.get_by_role("textbox", name=work["jobTitle"], exact=True), "Editor")
    year = "۱۴۰۱" if row["persian_year"] else "1401"
    await put(main.locator('input[name="from_year"]'), year)
    current = main.get_by_role("checkbox", name=work["current"], exact=True)
    await target(current, 18)
    if mobile:
        await current.locator("..").tap()
    else:
        await travel(page, current)
        await page.keyboard.press("Space")
    await expect(current).to_be_checked()
    await expect(main.get_by_role("combobox", name=work["method"], exact=True)).to_have_value("work_email")
    await put(main.get_by_role("textbox", name=work["workEmail"], exact=True), work_email, secret=True)
    done("work-form")
    await submit(work["send"], detail + "?step=code")
    await expect(main.get_by_text(work["otpCode"], exact=True)).to_be_visible()
    await core.deliver_mail()
    work_code = await core.mailpit.code_for(work_email)
    done("work-code")
    await confirm(work_code, work["confirm"], detail + "?done=manual_review")
    await expect(main.get_by_text(work["next"]["manual_review"], exact=True)).to_be_visible()
    assert await verify(REVIEW) == grant
    done("manual-review")

    issued = await api.post(
        f"/v1/verification-requests/{request_id}/candidate-notices",
        headers={"Idempotency-Key": str(uuid4())},
        json={"check_ids": [check], "response_days": 5},
    )
    row["issue_status"] = issued.status_code
    assert issued.status_code == 201
    data = issued.json()
    assert data["request_id"] == request_id and data["check_ids"] == [check] and data["status"] == "sent"
    # Open the actual link, including a legacy, misrouted link if that is what was sent.
    sent = await delivery(re.escape(BASE) + r"((?:/en)?/c/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+){1,2})(?=\s|$)")
    row["canonical"] = bool(NOTICES.fullmatch(sent) and sent.startswith(prefix(lang) + "/c/")
                            and sent.endswith("/notices/" + data["id"]))
    done("delivery")

    # A new desktop context tests returning to the mailed notice via sign-in.
    # Touch cases continue in the candidate's existing browser.
    if not mobile:
        await page.context.close()
        page = await new_page()
        main = page.locator("main#main:visible")
    link = BASE + sent
    response = await page.goto(link)
    row["landing_status"] = response.status if response else 0
    assert row["canonical"] and row["landing_status"] == 200
    if not mobile:
        await signin()
    await screen(link)
    await expect(main.get_by_role("heading", name=notice["title"], level=1, exact=True)).to_be_visible()
    reply = main.get_by_role("textbox", name=notice["yourWords"], exact=True)
    await expect(reply).to_be_visible()
    assert await reply.evaluate("el => el.required")
    await expect(main.get_by_text(notice["sent"], exact=True)).to_have_count(0)
    done("open")

    explanation = ("I started as an editor in Farvardin and still work with this team." if lang == "en"
                   else "از فروردین به عنوان ویراستار شروع کردم و هنوز با همین گروه کار می‌کنم.")
    await put(reply, explanation)
    await submit(notice["send"], sent + "?done=sent")

    async def answered():
        await expect(main.get_by_text(notice["sent"], exact=True)).to_be_visible()
        await expect(main.get_by_text(notice["closed"], exact=True)).to_have_count(0)
        await expect(reply).to_have_count(0)
        await expect(main.get_by_role("button", name=notice["send"], exact=True)).to_have_count(0)
        assert row["reply_posts"] == 1

    await answered()
    done("send")
    await page.reload()
    await screen(link + "?done=sent")
    await answered()
    done("reload")
    await page.goto(link)
    await screen(link)
    await answered()
    done("reopen")

    # The notice token is not an invitation. Back must use the recipient's own
    # request on the Web app, via its regular Core handoff and distinct session.
    back = main.get_by_role("link", name=notice["back"], exact=True)
    destination = WEB + prefix(lang) + "/me/requests/" + request_id
    row["handoff"] = await back.get_attribute("href") == destination
    assert row["handoff"]
    await expect(back.locator('svg[aria-hidden="true"]')).to_be_visible()
    await use(back)
    await expect(page).to_have_url(destination, timeout=18_000)
    done("back")

    async def copy():
        await expect(page).to_have_url(destination)
        await expect(page.locator("html")).to_have_attribute("lang", lang)
        await expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
        await expect(main.get_by_role("heading", level=1, name=web["me"]["copyTitle"], exact=True)).to_be_visible()
        note = main.locator('[id="notice-' + data["id"] + '"]')
        await expect(note.get_by_text(web["me"]["noticeDone"], exact=True)).to_be_visible()
        await expect(note.locator("form")).to_have_count(0)
        await expect(main.get_by_text(web["report"]["partial"], exact=True)).to_be_visible()
        await expect(main.get_by_text(web["report"]["candidateCopy"], exact=True)).to_be_visible()
        await expect(main.locator("blockquote")).to_have_count(1)
        await expect(main.locator("blockquote")).to_have_text(explanation)
        await layout(page)

    await copy()
    done("candidate-copy")
    await page.reload()
    await copy()
    assert await verify(REVIEW) == grant
    done("saved-copy")


async def run_case(browser, core, api, cases, lang, width):
    mobile = width == 375
    item = cases[f"{lang}-{width}"] = {
        "passed": False, "phase": NOTICE_STEPS[0], "verified": [], "reply_posts": 0,
        "blocked": 0, "page_errors": 0, "persian_year": PERSIAN_YEAR and lang == "fa",
    }

    def save():
        checkpoint("notice", "browser", cases=cases)

    def done(step):
        index = len(item["verified"])
        assert step == NOTICE_STEPS[index]
        item["verified"].append(step)
        item["phase"] = NOTICE_STEPS[index + 1] if index + 1 < len(NOTICE_STEPS) else "browser"
        save()

    async def loopback(route):
        req = route.request
        path = urlsplit(req.url).path
        portal = req.url.startswith(BASE + "/")
        local = portal or req.url.startswith(WEB + "/") or req.url.startswith(core.base_url + "/")
        if local and req.method in ("GET", "HEAD"):
            return await route.continue_()
        if req.method == "POST":
            if req.url == core.base_url + "/signin" or (portal and FORMS.fullmatch(path)):
                return await route.continue_()
            if portal and NOTICES.fullmatch(path):
                item["reply_posts"] += 1
                return await route.continue_()
        item["blocked"] += 1
        await route.abort()

    async def new_page():
        ctx = await browser.new_context(
            viewport={"width": width, "height": 812 if mobile else 940},
            has_touch=mobile, is_mobile=mobile, reduced_motion="reduce", color_scheme="dark",
            locale="fa-IR" if lang == "fa" else "en-US", timezone_id="Asia/Tehran", service_workers="block",
        )
        ctx.set_default_timeout(9_000)
        ctx.set_default_navigation_timeout(20_000)
        await ctx.route("**/*", loopback)
        page = await ctx.new_page()
        page.on("pageerror", lambda _: item.update(page_errors=item["page_errors"] + 1))
        return page

    save()
    try:
        async with asyncio.timeout(100):
            await journey(core, api, lang, mobile, item, done, new_page)
        assert item["reply_posts"] == 1 and item["canonical"] and item["handoff"]
        assert not item["blocked"] and not item["page_errors"]
        item.update(passed=True, phase="complete")
    except Exception as error:
        item["error"] = ("timeout" if isinstance(error, (TimeoutError, BrowserTimeout))
                         else "check" if isinstance(error, AssertionError) else "interaction")
        item["lines"] = [frame.lineno for frame in traceback.extract_tb(error.__traceback__)
                         if frame.filename == __file__][-4:]
        for ctx in browser.contexts:
            for page in ctx.pages:
                url = page.url
                parsed = urlsplit(url)
                item["screen"] = (
                    "core" if url.startswith(core.base_url + "/") else
                    "web" if url.startswith(WEB + "/") else
                    "notice" if NOTICES.fullmatch(parsed.path) else
                    "work" if "/checks/" in parsed.path else
                    "portal" if url.startswith(BASE + "/") else "other"
                )
                code = parse_qs(parsed.query).get("error")
                if code:
                    allowed = {"validation-error", "invalid-transition", "bad-code", "otp-invalid"}
                    item["problem"] = code[0] if code[0] in allowed else "other"
    finally:
        for ctx in browser.contexts:
            await ctx.close()
        if item["passed"] and (item["page_errors"] or item["blocked"] or item["reply_posts"] != 1):
            item.update(passed=False, phase="browser", error="check")
        save()


@pytest.mark.anyio
async def test_notice_navigation(core):
    assert NOTICE
    cases = {}
    async with application(core):
        headers = await workspace(core, *person())
        async with httpx.AsyncClient(base_url=API, headers=headers, trust_env=False, timeout=30) as api:
            async with async_playwright() as play:
                browser = await play.chromium.launch(executable_path="/usr/bin/chromium", args=[
                    "--disable-background-networking", "--disable-dev-shm-usage", "--disable-gpu",
                    "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1",
                ])
                try:
                    for lang, width in MATRIX:
                        await run_case(browser, core, api, cases, lang, width)
                finally:
                    await browser.close()
        async with core.rt.sessionmaker() as session:
            for table in ("agent_runs", "ai_calls"):
                assert not await session.scalar(text(f"select count(*) from platform.{table}"))
        assert not core.rt.ai.router.configured
        assert all(item["passed"] for item in cases.values())
        checkpoint("notice", "replies-verified")

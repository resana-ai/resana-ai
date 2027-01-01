"""A synthetic applicant reviews two checks, changes their mind, confirms and withdraws."""

import asyncio
import json
import re
import secrets
import traceback
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from playwright.async_api import TimeoutError as BrowserTimeout, async_playwright, expect
from sqlalchemy import select, text

from resana_core.models.consent import Grant
from resana_core.models.identity import User
from shared_fixture import API, PORTAL, REPO, account, application, manifests as manifests, workspace
from shared_nav import CANDIDATE_STEPS, MATRIX, checkpoint
from shared_views import layout, prefix, press, reachable, travel

BASE = "http://127.0.0.1:25486"
KINDS = ("employment", "reference")
PENDING = dict.fromkeys(KINDS, "pending_consent")
ACCEPTED = {"employment": "awaiting_input", "reference": "declined"}
WITHDRAWN = {"employment": "cancelled", "reference": "declined"}
CHOICES = ("later", "agree", "decline")
CODE = r"\b(\d{6})\b"


def person():
    return secrets.token_hex(8) + "@resana.test", secrets.token_urlsafe(22) + "Aa1!"


async def invitation(core, api, lang, email):
    """Read only new messages to this one local mailbox. Never reuse a previous challenge."""
    assert email.endswith("@resana.test") and core.mailpit.api == "http://127.0.0.1:25483"

    async def inbox(http):
        reply = await http.get("/api/v1/search", params={"query": "to:" + email})
        assert reply.status_code == 200
        return [item["ID"] for item in reply.json()["messages"]]

    async with httpx.AsyncClient(base_url=core.mailpit.api, trust_env=False) as http:
        seen = set(await inbox(http))

    async def delivery(pattern=CODE):
        await core.deliver_mail()
        async with httpx.AsyncClient(base_url=core.mailpit.api, trust_env=False) as http:
            for _ in range(30):
                for message in await inbox(http):
                    if message in seen:
                        continue
                    seen.add(message)
                    body = (await http.get("/api/v1/message/" + message)).json()
                    match = re.search(pattern, body["Text"] or "")
                    if match:
                        return match.group(1)
                await asyncio.sleep(0.1)
        raise AssertionError("local-delivery")

    response = await api.post("/v1/verification-requests", headers={"Idempotency-Key": str(uuid4())}, json={
        "purpose": "pre_employment", "locale": lang, "candidate": {"name": "Casey Reid", "email": email},
        "checks": [{"type": "employment"}, {"type": "reference", "min_referees": 2}],
    })
    assert response.status_code == 201
    request = response.json()
    assert request["status"] == "awaiting_consent" and len(request["checks"]) == 2
    ids = {row["type"]: row["id"] for row in request["checks"]}
    assert set(ids) == set(KINDS) and len(set(ids.values())) == 2
    assert all(row["status"] == "pending_consent" for row in request["checks"])

    async def verify(states):
        res = await api.get("/v1/verification-requests/" + request["id"])
        assert res.status_code == 200
        checks = res.json()["checks"]
        assert len(checks) == 2 and {row["type"]: row["id"] for row in checks} == ids
        assert {row["type"]: row["status"] for row in checks} == states
        async with core.rt.sessionmaker() as db:
            grants = list((await db.scalars(select(Grant).join(User, User.id == Grant.user_id).where(
                User.email == email, Grant.org_id == api.headers["X-Resana-Org"],
                Grant.product == "tik", Grant.purpose == "tik.verification",
            ))).all())
        if states == PENDING:
            assert not grants
            return None
        grant, = grants
        assert grant.resource == "org:" + api.headers["X-Resana-Org"] and grant.scope == ["employment"]
        assert (grant.revoked_at is not None) == (states == WITHDRAWN)
        return grant.id

    path = await delivery(re.escape(BASE) + r"((?:/en)?/c/[a-zA-Z0-9_-]{14,})")
    return path, ids["employment"], delivery, verify


async def target(node, minimum=24):
    await expect(node).to_be_visible()
    await node.scroll_into_view_if_needed()
    await reachable(node, minimum)


async def choose(page, main, labels, mobile, values):
    for kind, value in zip(KINDS, values, strict=True):
        group = main.get_by_role("group", name=labels["kinds"][kind], exact=True)
        await expect(group.get_by_role("radio")).to_have_count(3)
        options = {key: group.get_by_role("radio", name=labels["invite"][key], exact=True)
                   for key in CHOICES}
        await expect(options["later"]).to_be_checked()
        for radio in options.values():
            await expect(radio).to_be_enabled()
            label = radio.locator("..")
            await label.scroll_into_view_if_needed()
            assert await label.evaluate("""el => {
                const b = el.getBoundingClientRect();
                return el.tagName === 'LABEL' && b.left >= -1 && b.right <= innerWidth + 1 &&
                    b.height >= 44 && b.width >= 44 && el.scrollWidth <= el.clientWidth + 1 &&
                    el.contains(document.elementFromPoint(b.x + b.width/2, b.y + b.height/2));
            }""")
        if mobile:
            await options[value].locator("..").tap()
        else:
            await travel(page, options["later"])
            for _ in range(CHOICES.index(value)):
                await page.keyboard.press("ArrowDown")
            await expect(options[value]).to_be_focused()
        await expect(options[value]).to_be_checked()


async def visit(page, core, api, lang, mobile, row, done):
    labels = json.loads((REPO / "apps/portal/src/i18n/messages" / f"{lang}.json").read_bytes())
    invite = labels["invite"]
    email, password = person()
    async with account(core, email, password, "Casey Reid"):
        pass  # The browser has no cookies from this signup.
    from_mail, employment, delivery, verify = await invitation(core, api, lang, email)
    plain = from_mail.removeprefix("/en")
    path = prefix(lang) + plain
    other = "en" if lang == "fa" else "fa"
    main = page.locator("main#main:visible")
    done("invitation")

    async def activate(node, minimum=24):
        await target(node, minimum)
        await press(page, node, mobile)

    async def screen(selected, expected):
        await expect(page).to_have_url(BASE + expected, timeout=14_000)
        await expect(page.locator("html")).to_have_attribute("lang", selected)
        await expect(page.locator("html")).to_have_attribute("dir", "rtl" if selected == "fa" else "ltr")
        await expect(main).to_be_visible()
        await expect(page.locator("header a[hreflang]")).to_be_visible()
        await layout(page)

    async def language(selected):
        link = page.locator(f'header a[hreflang="{selected}"]')
        await expect(link.locator('svg[aria-hidden="true"]')).to_be_visible()
        await expect(link).to_have_attribute("href", prefix(selected) + plain)
        await activate(link)
        await screen(selected, prefix(selected) + plain)

    async def handoff(key):
        # Never repair a destination with page.goto. Retain the failure and recover
        # through the actual switcher so the rest of the flow is still measured.
        await page.wait_for_url(lambda url: url in (BASE + plain, BASE + "/en" + plain))
        current = "en" if page.url == BASE + "/en" + plain else "fa"
        await screen(current, prefix(current) + plain)
        await expect(main.get_by_role("heading", name="Studio Calendar", level=1)).to_be_visible()
        row[key] = current == lang and (key != "entry_locale" or from_mail == path)
        if current != lang:
            await language(lang)

    async def action(label, key, value):
        await activate(main.get_by_role("button", name=label, exact=True))
        await page.wait_for_url(lambda url: key in parse_qs(urlsplit(url).query) or
                                "error" in parse_qs(urlsplit(url).query))
        await screen(lang, path + "?" + key + "=" + value)

    async def code_step(title):
        await expect(main.get_by_role("heading", name=invite[title], exact=True)).to_be_visible()
        code = main.get_by_role("textbox", name=labels["code"]["label"], exact=True)
        await expect(code).to_have_attribute("autocomplete", "one-time-code")
        await expect(code).to_have_attribute("inputmode", "numeric")
        await target(code)
        return code, await delivery()

    async def review(first, second):
        await choose(page, main, labels, mobile, (first, second))
        await action(invite["sendCode"], "step", "code")
        code, digits = await code_step("codeTitle")
        for kind, choice in zip(KINDS, (first, second), strict=True):
            summary = main.locator("strong").filter(has_text=labels["kinds"][kind])
            await expect(summary).to_be_visible()
            await expect(summary.locator("..").locator("span")).to_have_text(invite[choice])
        await verify(PENDING)
        return code, digits

    async def enter(code, digits, label, outcome):
        if lang == "fa":
            digits = digits.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
        if mobile:
            await code.tap()
            await code.fill(digits)
        else:
            await travel(page, code)
            await page.keyboard.insert_text(digits)
        await expect(code).to_have_value(digits)
        await action(invite[label], "done", outcome)
        await expect(main.get_by_text(invite["done"][outcome], exact=True)).to_be_visible()

    result = await page.goto(BASE + from_mail)
    assert result and result.status == 200
    await handoff("entry_locale")
    done("entry")
    await language(other)
    await language(lang)
    await expect(main.get_by_role("radio")).to_have_count(0)
    done("language")

    section = main.get_by_role("region", name=invite["checksTitle"], exact=True)
    details = section.locator("details")
    await expect(details).to_have_count(2)
    for kind in KINDS:
        await expect(section.get_by_role("heading", name=labels["kinds"][kind], exact=True)).to_be_visible()
    for detail in await details.all():
        summary = detail.locator("summary")
        await expect(summary).to_have_text(invite["whatItSays"])
        await expect(detail.locator("p")).to_be_visible()
        for opened in (False, True):
            await activate(summary, minimum=1)
            await expect(detail.locator("p")).to_be_visible(visible=opened)
    done("disclosures")

    signin = main.get_by_role("link", name=invite["signIn"], exact=True)
    await expect(signin.locator('svg[aria-hidden="true"]')).to_be_visible()
    await activate(signin)
    await page.wait_for_url(lambda url: url.startswith(core.base_url + "/signin"))
    form = page.locator('form[action="/signin"]')
    await form.locator("[name=email]").fill(email)
    await form.locator("[name=password]").fill(password)
    await press(page, form.locator("button[type=submit]"), mobile)
    await screen(lang, path)
    done("signin")
    await expect(main.get_by_role("radio")).to_have_count(6)
    await expect(main.locator('input[value="later"]:checked')).to_have_count(2)
    done("controls")

    await action(invite["sendCode"], "error", "nothing-chosen")
    problem = labels["problems"]["nothing-chosen"]
    await expect(main.get_by_text(problem["title"], exact=True)).to_be_visible()
    await expect(main.get_by_text(problem["body"], exact=True)).to_be_visible()
    await verify(PENDING)
    done("empty-submit")
    await review("decline", "agree")
    done("first-review")
    back = main.get_by_role("link", name=labels["code"]["back"], exact=True)
    await expect(back.locator('svg[aria-hidden="true"]')).to_be_visible()
    await activate(back)
    await handoff("back_locale")
    await verify(PENDING)
    done("return")
    code, digits = await review("agree", "decline")
    done("correction")
    await enter(code, digits, "giveConsent", "consent")
    grant = await verify(ACCEPTED)
    done("confirm")

    await page.reload()
    await screen(lang, path + "?done=consent")
    await expect(main.get_by_text(invite["done"]["consent"], exact=True)).to_be_visible()
    await expect(main.get_by_role("radio")).to_have_count(0)
    assert await verify(ACCEPTED) == grant
    done("reload")
    details_link = main.get_by_role("link", name=invite["giveDetails"], exact=True)
    await expect(details_link.locator('svg[aria-hidden="true"]')).to_be_visible()
    await activate(details_link)
    await screen(lang, path + "/checks/" + employment)
    form_labels = labels["checkInput"]
    await expect(main.get_by_role("heading", name=form_labels["title"]["employment"], level=1)).to_be_visible()
    for key in ("employer", "jobTitle"):
        await target(main.get_by_role("textbox", name=form_labels[key], exact=True))
    method = main.get_by_role("combobox", name=form_labels["method"], exact=True)
    await target(method)
    await expect(method).to_have_value("work_email")
    await activate(main.get_by_role("link", name=form_labels["back"], exact=True))
    await screen(lang, path)
    done("details")

    await action(invite["withdraw"], "step", "revoke")
    code, digits = await code_step("revokeCodeTitle")
    assert await verify(ACCEPTED) == grant
    await enter(code, digits, "revokeConfirm", "revoked")
    assert await verify(WITHDRAWN) == grant
    done("withdraw")
    await page.reload()
    await screen(lang, path + "?done=revoked")
    await expect(main.get_by_text(invite["done"]["revoked"], exact=True)).to_be_visible()
    await expect(main.locator('input[name="consent_id"], input[name="code"], fieldset')).to_have_count(0)
    assert await verify(WITHDRAWN) == grant
    done("receipt")


async def run_case(browser, core, api, cases, lang, width):
    mobile = width == 375
    item = {"passed": False, "verified": [], "phase": CANDIDATE_STEPS[0], "blocked": 0, "page_errors": 0}
    cases[f"{lang}-{width}"] = item

    def save():
        checkpoint("candidate", "browser", cases=cases)

    def done(step):
        index = len(item["verified"])
        assert CANDIDATE_STEPS[index] == step
        item["verified"].append(step)
        item["phase"] = (CANDIDATE_STEPS[index + 1] if index + 1 < len(CANDIDATE_STEPS) else "locale")
        save()

    async def loopback(route):
        req = route.request
        portal = req.url.startswith(BASE + "/")
        local = portal or req.url.startswith(core.base_url + "/")
        post = req.url == core.base_url + "/signin" or (
            portal and re.fullmatch(r"(?:/en)?/c/[a-zA-Z0-9_-]{14,}", urlsplit(req.url).path)
        )
        if local and (req.method in ("GET", "HEAD") or (post and req.method == "POST")):
            return await route.continue_()
        item["blocked"] += 1
        await route.abort()

    save()
    ctx = await browser.new_context(
        viewport={"width": width, "height": 812 if mobile else 940},
        has_touch=mobile, is_mobile=mobile, reduced_motion="reduce", color_scheme="dark",
        locale="fa-IR" if lang == "fa" else "en-US", timezone_id="Asia/Tehran", service_workers="block",
    )
    try:
        ctx.set_default_timeout(9_000)
        ctx.set_default_navigation_timeout(20_000)
        await ctx.route("**/*", loopback)
        page = await ctx.new_page()
        page.on("pageerror", lambda _: item.update(page_errors=item["page_errors"] + 1))
        async with asyncio.timeout(100):
            await visit(page, core, api, lang, mobile, item, done)
        assert item["entry_locale"] and item["back_locale"]
        item["phase"] = "browser"
        assert not item["blocked"] and not item["page_errors"]
        item.update(passed=True, phase="complete")
    except Exception as error:
        item["error"] = ("timeout" if isinstance(error, (TimeoutError, BrowserTimeout))
                         else "check" if isinstance(error, AssertionError) else "interaction")
        item["lines"] = [frame.lineno for frame in traceback.extract_tb(error.__traceback__)
                         if frame.filename == __file__][-4:]
    finally:
        await ctx.close()
        if item["passed"] and (item["page_errors"] or item["blocked"]):
            item.update(passed=False, phase="browser", error="check")
        save()


@pytest.mark.anyio
async def test_candidate_navigation(core):
    assert PORTAL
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
        if all("receipt" in item["verified"] for item in cases.values()):
            checkpoint("candidate", "withdrawals-verified")
        assert all(item["passed"] for item in cases.values())

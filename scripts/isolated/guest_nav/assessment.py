"""One real free, untimed practice attempt per browser context."""

from datetime import datetime
import re
from urllib.parse import urlsplit

from playwright.async_api import expect


async def take_assessment(j, db, user):
    page, view, text = j.page, j.view, j.copy

    async def current():
        row, = await db.fetch("""
            SELECT id, mode, locale, status, simulate, feedback_mode, deadline_at, submitted_at
            FROM tavan_api.attempts WHERE user_id=$1
        """, user)
        assert row["mode"] == "practice" and row["locale"] == j.lang
        assert row["feedback_mode"] == "end" and not row["simulate"] and not row["deadline_at"]
        return row

    async def answers():
        row, = await db.fetch("""
            SELECT version FROM tavan_api.responses WHERE attempt_id=$1 AND answer IS NOT NULL
        """, attempt["id"])
        assert row["version"] == 1

    j.step("settings")
    form = page.locator('form:has(input[name="slug"])')
    await expect(form.locator('input[name="locale"]')).to_have_value(j.lang)
    await expect(form.locator('input[name="slug"]')).to_have_value("english-grammar-basic")
    await j.choose(form.locator('select[name="feedback_mode"]'), "end")
    simulate = form.get_by_role("checkbox")
    await expect(simulate).not_to_be_checked()
    for on in (True, False):
        await j.action(simulate, key="Space")
        await expect(simulate).to_be_checked(checked=on)

    j.step("handoff")
    await j.action(form.locator('button[type="submit"]'))
    await page.wait_for_url(lambda url: url.startswith(j.side + "/") and urlsplit(url).path.endswith("/check"))
    attempt = await current()
    assert attempt["status"] == "in_progress" and not attempt["submitted_at"]
    assert view.get("exchanges") == 1
    base = j.side + j.prefix + "/a/" + attempt["id"]
    view["entry_locale_match"] = page.url == base + "/check"
    await expect(page).to_have_url(base + "/check")
    await j.layout(text["check"]["title"])

    j.step("rules")
    await j.action(page.locator("main a[href$='/rules']"))
    await expect(page).to_have_url(base + "/rules")
    agree = page.locator("main [role=checkbox]").first
    begin = page.get_by_role("button", name=text["rules"]["begin"], exact=True)
    await expect(begin).to_be_disabled()
    await j.action(agree, key="Space")
    await j.action(begin, icon=True)
    first = base + "/s/0/q/0"
    await expect(page).to_have_url(first)
    choice = page.locator("main input[type=radio], main input[type=checkbox]").first
    await expect(choice).to_be_enabled()
    await expect(page.get_by_label(text["exam"]["timeLeft"], exact=True)).to_have_text(text["exam"]["untimed"])
    await j.layout()

    j.step("flag")
    flag = page.locator("main button[aria-pressed]").first
    await expect(flag).to_have_accessible_name(text["exam"]["mark"])
    async with page.expect_response(lambda r: r.request.method == "PUT" and "/marks/" in r.url) as marked:
        await j.action(flag, icon=True)
    assert (await marked.value).ok
    await expect(flag).to_have_attribute("aria-pressed", "true")
    await expect(flag).to_have_accessible_name(text["exam"]["unmark"])

    j.step("save")
    async with page.expect_response(lambda r: r.request.method == "PUT" and "/responses/" in r.url) as saved:
        await j.action(choice, key="Space")
    assert (await saved.value).status == 200
    await expect(choice).to_be_checked()
    await expect(page.locator("header [aria-live=polite]").first).to_have_text(text["exam"]["save"]["saved"])
    await answers()

    j.step("reload")
    assert (await page.reload()).ok
    await expect(choice).to_be_enabled()
    await expect(choice).to_be_checked()
    await expect(flag).to_have_attribute("aria-pressed", "true")
    await j.layout()

    j.step("map")
    links = page.locator("aside ol a")
    await expect(links.first).to_have_attribute("aria-current", "step")
    await expect(links.first).to_have_accessible_name(re.compile("⚑.*✓"))
    assert await links.evaluate_all("""anchors => anchors.length > 1 && anchors.every(el =>
        el.offsetWidth >= 44 && el.offsetHeight >= 44 && el.getAttribute('aria-label')?.trim())""")
    count = await links.count()
    await j.action(links.last)
    await expect(page).to_have_url(base + f"/s/0/q/{count - 1}")
    await expect(links.last).to_have_attribute("aria-current", "step")
    await expect(page.locator("aside ol a:visible")).to_have_count(count)
    await j.layout()

    j.step("review")
    await j.action(page.locator("main a[href$='/review']"), icon=True)
    await expect(page).to_have_url(base + "/review")
    await j.layout(text["review"]["title"])
    await expect(page.locator('main a[href$="/s/0/q/0"]')).to_have_count(1)
    submit = text["review"]["submit"]
    opener = page.locator("main").get_by_role("button", name=submit, exact=True)
    dialog = page.get_by_role("alertdialog", name=submit, exact=True)
    await j.action(opener, icon=True)
    await expect(dialog.get_by_role("button", name=text["common"]["cancel"], exact=True)).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(dialog).to_be_hidden()
    await expect(opener).to_be_focused()
    assert (await current())["status"] == "in_progress" and not view.get("submits")
    view["dialog_returns"] = 1

    j.step("confirm")
    await j.action(opener)
    await j.action(dialog.get_by_role("button", name=submit, exact=True))
    await expect(page).to_have_url(base + "/done", timeout=18000)
    j.step("receipt")
    await j.layout(text["done"]["title"])
    complete = await current()
    assert complete["status"] == "scored"
    stamp = await page.locator("main time").get_attribute("datetime")
    assert datetime.fromisoformat(stamp) == complete["submitted_at"]
    await page.go_back(wait_until="domcontentloaded")
    receipt = page.get_by_role("link", name=text["done"]["viewReceipt"], exact=True)
    await expect(receipt).to_be_visible()
    await expect(opener).to_have_count(0)
    await j.action(receipt)
    await expect(page).to_have_url(base + "/done")
    assert (await page.reload()).ok
    await expect(page.locator("main time")).to_have_attribute("datetime", stamp)

    j.step("return")
    route = j.prefix + "/me/attempts"
    detail = route + "/" + attempt["id"]
    back = page.get_by_role("link", name=text["done"]["toResults"], exact=True)
    await expect(back).to_have_attribute("href", j.web + detail)
    await j.action(back, icon=True)
    await expect(page).to_have_url(j.web + detail)
    crumb = page.locator(f'main a[href="{route}"]:visible')
    await j.action(crumb)
    await expect(page).to_have_url(j.web + route)
    await j.layout(j.labels["attempts"]["title"])

    j.step("filter")
    results = page.locator(f'main a[href="{detail}"]:visible')
    await expect(results).to_have_count(1)
    field = page.locator('main [role="search"] select')
    await j.choose(field, "employer")
    await expect(page).to_have_url(j.web + route + "?mode=employer")
    await expect(results).to_have_count(0)
    await expect(page.get_by_text(j.labels["attempts"]["empty"], exact=True)).to_be_visible()
    await j.choose(field, "")
    await expect(page).to_have_url(j.web + route)
    await expect(results).to_have_count(1)
    await j.choose(field, "practice")
    await expect(page).to_have_url(j.web + route + "?mode=practice")
    await expect(page.locator('main [role="search"]')).to_have_attribute("aria-busy", "false")
    await expect(results).to_have_count(1)

    j.step("restore")
    await j.action(results)
    await expect(page).to_have_url(j.web + detail)
    await expect(crumb).to_be_visible()
    await page.go_back(wait_until="domcontentloaded")
    await expect(page).to_have_url(j.web + route + "?mode=practice")
    await expect(field).to_have_value("practice")
    await expect(results).to_have_count(1)
    await j.choose(field, "")
    await expect(page).to_have_url(j.web + route)
    await expect(page.locator('main [role="search"]')).to_have_attribute("aria-busy", "false")
    await j.panel()
    j.step("detail")
    await j.action(results)
    await expect(page).to_have_url(j.web + detail)
    await expect(crumb).to_be_visible()
    await j.layout()

    j.step("persisted")
    assert await current() == complete
    await answers()
    assert view["saves"] == view["submits"] == view["exchanges"] == 1
    view["records"] = 1

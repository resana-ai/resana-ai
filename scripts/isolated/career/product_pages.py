"""Follow Core's real links into the two locally served product web clients."""

import json
from urllib.parse import urljoin

from playwright.async_api import expect

from actions import PRODUCT, snapshot
from flows import NOTE, OTHER_TITLE, STUDIO


async def follow(page, link, destination, lang):
    """Exercise the actual link, including any sign-in and return redirects."""
    await expect(link).to_be_visible(timeout=20_000)
    href = await link.get_attribute("href")
    assert href and urljoin(page.url, href) == destination
    if lang == "fa":
        await link.tap()
    else:
        await link.press("Enter")
    await expect(page).to_have_url(destination, timeout=25_000)
    await expect(page.locator("html")).to_have_attribute("lang", lang)
    await expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
    await expect(page.locator("main h1")).to_be_visible(timeout=20_000)


async def check_fit(page):
    await page.evaluate("document.fonts.ready.then(() => true)")
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


async def masir(page, rows, expected, prefix, lang):
    items = [row for row in rows["library_items"] if row["title"] in expected]
    assert len(items) == len(expected) == 3 and len({row["user_id"] for row in items}) == 1
    await follow(page, page.locator("#cp-messages .cp-library a"), prefix + "/saved?view=own", lang)
    main = page.locator("main")
    heading = "کتاب‌ها و دوره‌های خودم" if lang == "fa" else "My own books and courses"
    await expect(main.locator("h1")).to_have_text(heading)
    for item in items:
        assert item["progress"] == expected[item["title"]]
        row = main.locator("li").filter(has=page.locator(f'a[href$="/saved/{item["id"]}"]'))
        await expect(row).to_have_count(1)
        await expect(row.get_by_role("link")).to_have_text(item["title"])
        await expect(row.get_by_role("progressbar")).to_have_attribute("aria-valuenow", str(item["progress"]))
    await expect(main).not_to_contain_text(OTHER_TITLE)
    await expect(main).not_to_contain_text(NOTE)
    await check_fit(page)

    reading, = [item for item in items if item["progress"] == 40]
    path = "/saved/" + str(reading["id"])
    await follow(page, main.locator(f'a[href$="{path}"]'), prefix + path, lang)
    for reload in (False, True):
        if reload:
            await page.reload()
        await expect(main.locator("h1")).to_have_text(reading["title"], timeout=20_000)
        form = main.locator('form:has(textarea[name="notes"])')
        await expect(form.locator('input[name="item_id"]')).to_have_value(str(reading["id"]))
        progress = form.locator('select[name="progress"]')
        await expect(progress).to_be_visible()
        await expect(progress).to_have_value("40")
        notes = form.locator('textarea[name="notes"]')
        await expect(notes).to_be_editable()
        await expect(notes).to_have_value(reading["notes"])
        await check_fit(page)


async def jooya(page, rows, expected, prefix, lang):
    # Correlate by the stored relationships, not by position or employer.
    draft, = [row for row in rows["application_submissions"] if row["status"] == "draft"]
    assert expected["applications"][str(draft["id"])] == "draft"
    package, = [row for row in rows["application_packages"] if row["id"] == draft["package_id"]]
    card, = [row for row in rows["approval_cards"] if row["submission_id"] == draft["id"]]
    opening, = [row for row in rows["opportunities"] if row["id"] == package["opportunity_id"]]
    assert card["decision"] == "pending" and card["package_id"] == package["id"]
    assert expected["opportunities"][str(opening["id"])] == opening["status"] == "preparing"
    answers = package["answers"]
    if isinstance(answers, str):
        answers = json.loads(answers)
    assert not card["edited_payload"] and package["cover_letter"] and not answers
    assert opening["company_name"] == STUDIO
    letter = package["cover_letter"]
    dest = prefix + "/applications/" + str(draft["id"])
    core_panel = page.locator('#cp-messages .cp-job-tracker[data-group="applications"]')
    await follow(page, core_panel.locator(f'li a[href="{dest}"]'), dest, lang)
    main = page.locator("main")
    await expect(main.locator("h1")).to_have_text(opening["title"])
    waiting = "هنوز منتظر تأیید شماست" if lang == "fa" else "Still waiting for your approval"
    await expect(main.get_by_text(waiting, exact=True)).to_be_visible()
    method = "روش ارسال" if lang == "fa" else "Delivery method"
    await expect(main.get_by_text(method, exact=True)).to_be_visible()
    if draft["channel"] == "resana_apply":
        route = "از طریق رسانا" if lang == "fa" else "Through Resana"
    else:
        route = "خودتان می‌فرستید" if lang == "fa" else "You send it yourself"
    await expect(main.get_by_text(route, exact=True)).to_be_visible()
    await expect(main.get_by_text("Sent by you", exact=True)).to_have_count(0)
    await expect(main.get_by_text(letter.strip(), exact=True)).to_be_visible()
    await check_fit(page)

    path = "/opportunities/" + str(opening["id"])
    await follow(page, main.locator(f'a[href$="{path}"]'), prefix + path, lang)
    await expect(main.locator("h1")).to_have_text(opening["title"])
    await expect(main).to_contain_text(STUDIO)
    posting = json.loads(opening["raw_posting"])
    await expect(main).to_contain_text(posting["description"])
    ready = "نامه آماده است، ولی هنوز فرستاده نشده." if lang == "fa" else "The letter is ready and has not been sent."
    await expect(main.get_by_text(ready, exact=True)).to_be_visible()
    await check_fit(page)

    # Open the exact pending review and leave every decision untouched.
    path = "/approvals/" + str(card["id"])
    await follow(page, main.locator(f'a[href$="{path}"]'), prefix + path, lang)
    for reload in (False, True):
        if reload:
            await page.reload()
        await expect(main.locator("h1")).to_have_text(opening["title"], timeout=20_000)
        editor = main.locator('textarea[name="letter"]')
        await expect(editor).to_be_visible()
        await expect(editor).to_be_editable()
        await expect(editor).to_have_value(letter)
        await check_fit(page)


async def visit_detail(page, db, records, prefix, lang):
    """Run after the Core filters have been reset, inside the same signed-in context."""
    assert lang in ("en", "fa")
    rows = await snapshot(db)
    check = {"masir": masir, "jooya": jooya}[PRODUCT]
    await check(page, rows, records, prefix, lang)
    assert await snapshot(db) == rows

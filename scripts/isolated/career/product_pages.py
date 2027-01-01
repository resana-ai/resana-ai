"""Follow Core's real links into the two locally served product web clients."""

import json
from contextlib import suppress
from urllib.parse import urljoin, urlsplit

from playwright.async_api import Error, expect

from actions import PRODUCT, snapshot
from flows import NOTE, OTHER_TITLE, STUDIO
from progress import navigation


async def follow(page, link, destination, lang, step, title):
    """Follow the real link or reload a previously checked detail, then wait for the active route."""
    target = urlsplit(destination)
    statuses = {}

    def observe(response):
        # A Next transition may use a prefetched route and have no new response.
        # Keep only status codes for this document or its route fetch, ignoring query strings.
        kind = response.request.resource_type
        if kind in {"document", "fetch"} and urlsplit(response.url)[:3] == target[:3]:
            statuses[kind] = response.status

    # Both apps use cacheComponents. After an in-app transition a hidden previous
    # page can remain in the same main, even with the same title as the new one.
    main = page.locator("main:visible")
    heading = main.locator("h1:visible")
    stage = "link"
    page.on("response", observe)
    try:
        if link is None:
            assert step in ("book-reload", "review-reload") and page.url == destination
            await page.reload()
        else:
            await expect(link).to_be_visible(timeout=20_000)
            href = await link.get_attribute("href")
            assert href and urljoin(page.url, href) == destination
            if lang == "fa":
                await link.tap()
            else:
                await link.press("Enter")
        stage = "url"
        await expect(page).to_have_url(destination, timeout=25_000)
        stage = "locale"
        await expect(page.locator("html")).to_have_attribute("lang", lang)
        await expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
        stage = "main"
        await expect(main).to_have_count(1, timeout=20_000)
        stage = "heading"
        await expect(heading).to_have_count(1, timeout=20_000)
        await expect(heading).to_be_visible()
        stage = "title"
        await expect(heading).to_have_text(title, use_inner_text=True, timeout=20_000)
        stage = "status"
        assert all(200 <= status < 400 for status in statuses.values())
        stage = "ready"
        return main
    finally:
        page.remove_listener("response", observe)
        counts = {}
        with suppress(Error):
            counts["headings"] = await page.locator("main h1").count()
            counts["visible_headings"] = await heading.count()
            counts["visible_mains"] = await main.count()
        navigation(step, lang, stage, counts, statuses)


async def check_fit(page):
    await page.evaluate("document.fonts.ready.then(() => true)")
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


async def masir(page, rows, expected, prefix, lang):
    items = [row for row in rows["library_items"] if row["title"] in expected]
    assert len(items) == len(expected) == 3 and len({row["user_id"] for row in items}) == 1
    heading = "کتاب‌ها و دوره‌های خودم" if lang == "fa" else "My own books and courses"
    main = await follow(page, page.locator("#cp-messages .cp-library a"), prefix + "/saved?view=own",
                        lang, "library", heading)
    for item in items:
        assert item["progress"] == expected[item["title"]]
        row = main.locator("li:visible").filter(has=page.locator(f'a[href$="/saved/{item["id"]}"]:visible'))
        await expect(row).to_have_count(1)
        await expect(row.get_by_role("link")).to_have_text(item["title"])
        await expect(row.get_by_role("progressbar")).to_have_attribute("aria-valuenow", str(item["progress"]))
    await expect(main).not_to_contain_text(OTHER_TITLE)
    await expect(main).not_to_contain_text(NOTE)
    await check_fit(page)

    reading, = [item for item in items if item["progress"] == 40]
    path = "/saved/" + str(reading["id"])
    link = main.locator(f'a[href$="{path}"]:visible')
    for step, action in (("book", link), ("book-reload", None)):
        main = await follow(page, action, prefix + path, lang, step, reading["title"])
        form = main.locator('form:has(textarea[name="notes"]:visible)')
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
    main = await follow(page, core_panel.locator(f'li a[href="{dest}"]'), dest, lang, "draft", opening["title"])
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
    link = main.locator(f'a[href$="{path}"]:visible')
    main = await follow(page, link, prefix + path, lang, "opening", opening["title"])
    await expect(main).to_contain_text(STUDIO, use_inner_text=True)
    posting = json.loads(opening["raw_posting"])
    await expect(main).to_contain_text(posting["description"], use_inner_text=True)
    ready = "نامه آماده است، ولی هنوز فرستاده نشده." if lang == "fa" else "The letter is ready and has not been sent."
    await expect(main.get_by_text(ready, exact=True)).to_be_visible()
    await check_fit(page)

    # Open the exact pending review and leave every decision untouched.
    path = "/approvals/" + str(card["id"])
    link = main.locator(f'a[href$="{path}"]:visible')
    for step, action in (("review", link), ("review-reload", None)):
        main = await follow(page, action, prefix + path, lang, step, opening["title"])
        editor = main.locator('textarea[name="letter"]:visible')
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

"""A participant selects a published practice template and completes a written rehearsal."""

from urllib.parse import parse_qs, urlsplit

from playwright.async_api import expect


def response(page, suffix, method="POST"):
    return page.expect_response(
        lambda result: result.request.method == method and urlsplit(result.url).path.endswith(suffix),
    )


async def room_language(j):
    """Record entry as-is. Exercise the switcher even if a language was lost on the way in."""
    page = j.page
    current = await page.locator("html").get_attribute("lang")
    assert current in {"en", "fa"}
    path = urlsplit(page.url).path.removeprefix("/en/")
    path = "/" + path.lstrip("/")
    assert path.startswith("/r/") and len(path.split("/")) == 3
    target = j.side + j.prefix + path
    j.view["entry_locale_match"] = current == j.lang and page.url == target
    opener = page.get_by_role("button", name="Language" if current == "en" else "زبان", exact=True)
    menu = page.get_by_role("menu")
    await j.action(opener)
    await expect(menu).to_be_visible()
    other = "fa" if current == "en" else "en"
    option = menu.locator(f'a[hreflang="{other}"]')
    await expect(option).to_have_attribute("href", ("/en" if other == "en" else "") + path)
    await page.keyboard.press("Escape")
    await expect(menu).to_be_hidden()
    await expect(opener).to_be_focused()
    j.view["menu_returns"] = 1
    if current != j.lang:
        await j.action(opener)
        await j.action(option, menu=True)
        j.view["manual_switch"] = 1
    await expect(page).to_have_url(target)
    await expect(page.get_by_test_id("disclosure")).to_be_visible()
    await j.layout()
    return target


async def written_turns(j):
    page = j.page
    messages = page.get_by_test_id("log").locator(":scope > li")
    field = page.get_by_test_id("answer")
    send = page.get_by_test_id("send")
    await expect(messages.nth(1)).to_be_visible(timeout=20000)
    await expect(send).to_be_disabled()
    await j.layout()
    draft = (
        "I checked the dispatch time with the warehouse."
        if j.lang == "en" else "زمان ارسال را از انبار پرسیدم."
    )
    async with response(page, "/draft", "PUT") as saved:
        await j.type_text(field, draft)
    assert (await saved.value).status == 204

    j.step("reload")
    assert (await page.reload()).ok
    await expect(field).to_have_value(draft)
    await expect(messages.nth(1)).to_be_visible()
    await j.layout()

    j.step("repeat")
    count = await messages.count()
    repeat = page.get_by_role("button", name=j.copy["room"]["repeat"], exact=True)
    async with response(page, "/text-turns") as repeated:
        await j.action(repeat, icon=True)
    assert (await repeated.value).status == 202
    await expect(messages.nth(count)).to_be_visible(timeout=14000)
    await expect(field).to_have_value(draft)
    assert not j.view.get("answers")
    assert (await page.reload()).ok
    await expect(field).to_have_value(draft)
    await expect(messages.nth(1)).to_be_visible()

    j.step("answers")
    proceed = page.get_by_test_id("continue")
    closing = page.get_by_role("heading", name=j.copy["room"]["closingTitle"], exact=True)
    for index in range(20):
        if urlsplit(page.url).path.endswith("/done") or await closing.is_visible():
            break
        if await proceed.is_visible():
            before = await messages.count()
            async with response(page, "/text-turns") as resumed:
                await j.action(proceed, icon=True)
            assert (await resumed.value).status == 202
            await expect(messages.nth(before)).to_be_visible(timeout=14000)
            await expect(field).to_be_editable()
        story = (
            f"Order {index + 1} was delayed. I checked the dispatch time with the warehouse. "
            "I contacted the customer and arranged delivery for the next day. The parcel arrived on time."
            if j.lang == "en" else
            f"سفارش {index + 1} دیر رسید. زمان ارسال را از انبار پرسیدم. "
            "با مشتری صحبت کردم و برای روز بعد هماهنگ کردم. بسته به موقع تحویل شد."
        )
        await j.type_text(field, story)
        before = await messages.count()
        async with response(page, "/text-turns") as accepted:
            await j.action(send, icon=True)
        assert (await accepted.value).status == 202
        await page.wait_for_function("""n =>
            location.pathname.endsWith('/done') ||
            document.querySelectorAll('[data-testid=log] > li').length >= n + 2 ||
            !!document.querySelector('[data-testid=continue]')""", arg=before, timeout=18000)
    await page.wait_for_url("**/done", timeout=15000)
    assert j.view["answers"] > 1


async def interview(j, db, user):
    page, view = j.page, j.view
    route = j.prefix + "/practice"
    start = j.web + route
    labels = j.labels["practice"]
    await j.layout(labels["title"])
    await j.panel()

    j.step("filter")
    # The rehearsal has its own link to the selected role. Count directory
    # cards independently so a second entry point cannot hide a missing card.
    options = page.locator(f'main ul > li a[href^="{route}/tpl_"]:visible')
    rehearsal = page.locator("main #rehearsal")
    full = rehearsal.locator(f'a[href^="{route}/tpl_"]:visible')
    choices = rehearsal.locator("select option")
    await expect(options.nth(1)).to_be_visible()
    total = await options.count()
    await expect(choices).to_have_count(total)
    view["initial_cards"] = total
    form = page.locator("main form:has(select[name=role])")
    role = form.locator('select[name="role"]')
    tpl = route + "/tpl_general"

    async def filtered_results():
        await expect(role).to_have_value("general")
        view[view["step"] + "_counts"] = {
            "cards": await options.count(), "rehearsal_roles": await choices.count(),
            "rehearsal_links": await full.count(),
        }
        await expect(options).to_have_count(1)
        await expect(options).to_have_attribute("href", tpl)
        await expect(options).to_have_accessible_name(labels["details"])
        await expect(choices).to_have_count(1)
        await expect(rehearsal.locator("select")).to_have_value("tpl_general")
        await expect(full).to_have_count(1)
        await expect(full).to_have_attribute("href", tpl)
        await expect(full).to_have_accessible_name("Full role practice" if j.lang == "en" else "تمرین کامل نقش")

    await j.choose(role, "general")
    await j.action(form.locator('button[type="submit"]'))
    await page.wait_for_url(lambda url: urlsplit(url).path == route
                            and parse_qs(urlsplit(url).query).get("role") == ["general"])
    filtered = page.url
    await filtered_results()
    await j.action(options)
    await expect(page).to_have_url(j.web + tpl)
    panel = page.locator('main form:has(input[name="template_id"])')
    await expect(panel).to_be_visible()

    j.step("restore")
    await page.go_back(wait_until="domcontentloaded")
    await expect(page).to_have_url(filtered)
    await filtered_results()
    assert total > 1
    j.step("template")
    await j.action(full)
    await expect(page).to_have_url(j.web + tpl)
    await expect(panel.locator('input[name="template_id"]')).to_have_value("tpl_general")
    await expect(panel.locator("select[name=language]")).to_have_value(j.lang)
    await expect(panel.locator("select[name=mode]")).to_have_value("text")
    await j.choose(panel.locator("select[name=duration_min]"), "10")
    await j.layout()

    j.step("handoff")
    await j.action(panel.locator('button[type="submit"]'))
    await page.wait_for_url(lambda url: url.startswith(j.side + "/") and "/r/" in urlsplit(url).path)
    await expect(page.get_by_test_id("disclosure")).to_be_visible()
    row, = await db.fetch("""
        SELECT id, type, template_id, mode, language, status FROM sessions WHERE user_id=$1
    """, user)
    assert row["type"] == "practice" and row["template_id"] == "tpl_general"
    assert row["mode"] == "text" and row["language"] == j.lang and row["status"] == "waiting"

    j.step("language")
    room = await room_language(j)
    j.step("disclosure")
    go = page.get_by_test_id("continue")
    await expect(go).to_be_disabled()
    await expect(page.get_by_test_id("consent-recording")).not_to_be_checked()
    await j.action(page.get_by_test_id("consent-ai"), key="Space")
    text_mode = page.get_by_role("checkbox", name=j.copy["invite"]["accom_text_mode"], exact=True)
    await j.action(text_mode, key="Space")
    await expect(text_mode).to_be_checked()
    await expect(page.get_by_test_id("consent-recording")).not_to_be_checked()
    await j.action(go)

    j.step("preflight")
    await expect(page).to_have_url(room + "/check")
    await expect(page.get_by_role("radio")).to_have_count(1)
    await expect(page.get_by_role("radio")).to_be_checked()
    await j.layout()
    j.step("join")
    async with response(page, "/join") as entered:
        await j.action(page.get_by_test_id("start"))
    joined = await (await entered.value).json()
    assert joined["session_id"] == row["id"] and joined["mode"] == "text"
    assert not joined["recording"] and not joined.get("livekit")
    await expect(page).to_have_url(room + "/text")
    j.step("save")
    await written_turns(j)

    j.step("receipt")
    await expect(page).to_have_url(room + "/done")
    await expect(page.get_by_role("heading", name=j.copy["done"]["title"], exact=True)).to_be_visible()
    await j.layout()
    back = page.get_by_role("link", name=j.copy["done"]["practiceCta"], exact=True)
    await expect(back).to_have_attribute("href", start)
    await j.action(back, icon=True)
    j.step("return")
    await expect(page).to_have_url(start)
    await j.layout(labels["title"])
    history = page.locator('main section[aria-labelledby="history"] a[href*="/practice/sessions/"]')
    await expect(history).to_have_count(1)
    detail = route + "/sessions/" + row["id"]
    await expect(history).to_have_attribute("href", detail)
    j.step("detail")
    await j.action(history)
    await expect(page).to_have_url(j.web + detail)
    await j.layout(j.labels["feedback"]["title"])
    await expect(page.get_by_text(j.labels["feedback"]["pending"], exact=True)).to_be_visible()
    await page.go_back(wait_until="domcontentloaded")
    await expect(page).to_have_url(start)
    await expect(history).to_have_attribute("href", detail)
    await j.layout()

    j.step("persisted")
    final, = await db.fetch("""
        SELECT id, mode, status, type, ended_at, egress_id FROM sessions WHERE user_id=$1
    """, user)
    assert final["id"] == row["id"] and final["status"] == "completed" and final["ended_at"]
    assert final["mode"] == "text" and final["type"] == "practice" and not final["egress_id"]
    segments = await db.fetchval("""
        SELECT count(*) FROM transcript_segments
        WHERE session_id=$1 AND speaker='candidate' AND kind='answer'
    """, row["id"])
    assert segments == view["answers"]
    assert not await db.fetchval("SELECT count(*) FROM recordings WHERE session_id=$1", row["id"])
    view["records"] = 1

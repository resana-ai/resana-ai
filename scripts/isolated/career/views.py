"""Signed browser checks of Core, Jaryan, Jooya and Masir."""

from datetime import datetime
from urllib.parse import urlencode, urlsplit

from playwright.async_api import async_playwright, expect
from sqlalchemy import select

from resana_core.agents.runtime import AgentWorker
from resana_core.models import AgentToolCall

from actions import AGENT, PRODUCT, RUNS, snapshot
from flows import CONTACT, NOTE, OTHER_TITLE, ROLES, STUDIO
from product_pages import visit_detail
from progress import mark
from workspace_navigation import check_workspace

PLAYBOOK, READS = {
    "jaryan": ("jaryan_saved", [
        ("jaryan.list_saved_jobs", {"status": "all"}),
        ("jaryan.list_tracked_applications", {}),
    ]),
    "masir": ("masir_library", [("masir.list_my_library", {"progress_only": True})]),
    "jooya": ("jooya_applications", [
        ("jooya.list_jooya_applications", {}), ("jooya.list_jooya_opportunities", {}),
    ]),
}[PRODUCT]


async def complete(core, rid, owner, other, lang):
    worker = AgentWorker(core.rt, concurrency=1)
    assert await worker.claim() == rid
    state, definition = await worker._load(rid)
    assert state.run.private and state.run.input["playbook"] == PLAYBOOK and definition.id == AGENT
    plan = definition.playbook(PLAYBOOK)
    assert plan and not plan.prompt and not plan.summarize_only
    assert [(step.tool, step.arguments) for step in plan.steps] == READS
    assert not core.rt.ai.router.configured and "guidance" not in state.run.input
    await worker.drive(rid)
    path = RUNS + "/" + rid
    reply = await owner.browser.get(path, headers=owner.auth())
    assert reply.status_code == 200
    data = reply.json()
    assert data["status"] == "succeeded" and not data["pending_approvals"]
    assert data["input"]["locale"] == lang and data["input"]["playbook"] == PLAYBOOK
    assert data["agent"] == AGENT and data["org_id"] == owner.org_id
    assert data["requested_by"] == data["on_behalf_of"] == owner.user_id
    assert data["usage"]["model_calls"] == 0 and data["usage"]["tool_calls"] == len(READS)
    assert (await other.browser.get(path, headers=other.auth())).status_code == 404
    async with core.rt.sessionmaker() as session:
        calls = (await session.scalars(
            select(AgentToolCall).filter_by(run_id=rid).order_by(AgentToolCall.created_at)
        )).all()
        assert [(c.tool, c.arguments) for c in calls] == READS
        assert all(c.tool_class == "read" and c.status == "executed" and not c.approval_id for c in calls)
    results = data["output"]["results"]
    assert [r["tool"] for r in results] == [name for name, _ in READS]
    assert all(r["status"] == "ok" and not r.get("cut") for r in results)
    assert all(value not in str(results) for value in (*CONTACT.values(), NOTE, OTHER_TITLE))
    return [r["result"] for r in results]


async def press(target, lang):
    if lang == "fa":
        await target.tap()
    else:
        await target.press("Space")


async def reading(page, lang, results, expected, prefix):
    projection, = results
    assert projection["progress"]["total"] == len(projection["result"]) == 3
    assert {r["title"]: r["progress"] for r in projection["result"]} == expected
    assert all(set(r) == {"title", "author", "progress", "format"} for r in projection["result"])
    card = page.locator("#cp-messages .cp-library")
    await expect(card).to_be_visible(timeout=20_000)
    await expect(card.locator("dd")).to_have_text(["۱" if lang == "fa" else "1"] * 3)
    await expect(card.locator("a")).to_have_attribute("href", prefix + "/saved?view=own")
    mark("filters", locale=lang)
    choices = card.locator(".cp-library-filters button")
    for index, percentage in enumerate((40, 0, 100), 1):
        title, = [name for name, percent in expected.items() if percent == percentage]
        button = choices.nth(index)
        await press(button, lang)
        await expect(button).to_have_attribute("aria-pressed", "true")
        if lang == "en":
            await expect(button).to_be_focused()
        await expect(card.locator("li")).to_have_count(1)
        await expect(card.locator("li")).to_contain_text(title)
        await expect(card.locator("progress")).to_have_attribute("value", str(percentage))
    await press(choices.first, lang)
    await expect(card.locator("progress")).to_have_count(3)


async def jobs(page, lang, results, expected, prefix):
    for result, group, field, destination in (
        (results[0], "applications", "application_id", "/approvals"),
        (results[1], "opportunities", "opportunity_id", "/settings/rules"),
    ):
        entries = result[group]
        assert result["total"] == len(entries) == 2
        assert {entry[field]: entry["status"] for entry in entries} == expected[group]
        assert {entry["title"] for entry in entries} == set(ROLES)
        if group == "applications":
            assert not any(entry["submitted_at"] for entry in entries)
        card = page.locator(f'#cp-messages .cp-job-tracker[data-group="{group}"]')
        await expect(card).to_be_visible(timeout=20_000)
        links = card.locator("li a")
        await expect(links).to_have_count(2)
        await expect(card.locator(f'.cp-job-links a[href$="{destination}"]')).to_have_attribute(
            "href", prefix + destination,
        )
        mark("filters", locale=lang)
        search, status = card.get_by_role("searchbox"), card.locator("select")
        for entry in entries:
            await status.select_option(entry["status"])
            await search.fill("no such opening")
            await expect(links).to_have_count(0)
            await search.fill(entry["title"].split()[0])
            await expect(links).to_have_count(1)
            await expect(links).to_contain_text(entry["title"])
            await expect(links).to_have_attribute("href", f"{prefix}/{group}/{entry[field]}")
            await links.focus()
            await expect(links).to_be_focused()
            await status.select_option("")
            await search.clear()
            await expect(links).to_have_count(2)


async def tracked(page, lang, results, expected, prefix):
    saves, tracked_items = results
    assert saves["total"] == len(saves["items"]) == 2
    assert {r["job_id"]: r["title"] for r in saves["items"]} == {
        expected["first"]: ROLES[0], expected["second"]: ROLES[1],
    }
    for record in saves["items"]:
        assert record["employer"] == STUDIO and record["status"] == "open"
        assert "deadline" not in record and "next_action_at" not in record
    item, = tracked_items["items"]
    assert tracked_items["total"] == 1 and item["item_id"] == expected["item"]
    assert item["job_id"] == expected["first"] and item["title"] == ROLES[0]
    assert item["company_name"] == STUDIO and item["stage"] == "saved" and not item["applied_at"]
    assert datetime.fromisoformat(item["next_action_at"]) == expected["due"]
    assert not {"notes", "contact_name", "contact_email", "contact_phone"}.intersection(item)
    for (tool, _), count in zip(READS, (2, 1), strict=True):
        card = page.locator("#cp-messages details.studio-card").filter(has_text=tool)
        await expect(card).to_be_visible(timeout=20_000)
        rows = card.locator("tbody tr")
        await expect(rows).to_have_count(count)
        mark("filters", locale=lang)
        search = card.get_by_role("searchbox")
        await search.fill("Layout")
        await expect(rows).to_have_count(1)
        await expect(rows).to_contain_text(ROLES[0])
        selected = rows.get_by_role("checkbox")
        await press(selected, lang)
        await expect(selected).to_be_checked()
        await press(card.locator("[data-picked]"), lang)
        await expect(rows).to_have_count(1)
        await press(card.locator("[data-reset]"), lang)
        await expect(search).to_be_focused()
        await expect(rows).to_have_count(count)
    # A receipt available only inside the underlying run is insufficient.
    column = card.locator('[data-order="next_action_at"]')
    await expect(column).to_have_accessible_name(
        "Next action" if lang == "en" else "اقدام بعدی"
    )
    rendered = await page.evaluate(
        """([locale, iso]) => new Intl.DateTimeFormat(locale,
            {dateStyle:"medium", timeStyle:"short"}).format(new Date(iso))""",
        ["en-GB" if lang == "en" else "fa-IR", item["next_action_at"]],
    )
    cell = card.locator(f'tbody time[datetime="{item["next_action_at"]}"]')
    await expect(cell).to_be_visible()
    await expect(cell).to_have_text(rendered)
    await expect(card.locator("tbody")).to_contain_text(STUDIO)
    mark("filters", locale=lang, passed="date-column")



async def detail(page, web, prefix, expected, lang):
    # Follow the web app's own authorization code flow and registered callback.
    path = prefix.removeprefix(web) + "/tracker/" + expected["item"]
    await page.goto(web + "/api/auth/login?" + urlencode({"returnTo": path}))
    await expect(page).to_have_url(web + path, timeout=25_000)
    await expect(page.locator("html")).to_have_attribute("dir", "rtl" if lang == "fa" else "ltr")
    form = page.locator('form:has(input[name="contact_email"])')
    await expect(form).to_have_count(1)
    for field, value in {
        "title": ROLES[0], "company_name": STUDIO, **CONTACT, "notes": NOTE,
        "next_action_at_time": "۱۳:۴۵" if lang == "fa" else "13:45",
    }.items():
        control = form.locator(f'[name="{field}"]')
        await expect(control).to_be_visible()
        await expect(control).to_have_value(value)
    day = form.locator('input[type="hidden"][name="next_action_at_day"]')
    await expect(day).to_have_value(expected["due"].date().isoformat())
    await expect(form.locator('input[name="contact_email"]')).to_be_editable()
    await page.reload()
    await expect(form.locator('input[name="contact_email"]')).to_have_value(CONTACT["contact_email"])
    await expect(page.locator("html")).to_have_attribute("lang", lang)
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


async def visit(browser, core, db, owner, other, records, web, lang):
    before = await snapshot(db)
    mobile = lang == "fa"
    context = await browser.new_context(
        locale="fa-IR" if mobile else "en-GB", timezone_id="UTC", has_touch=mobile,
        viewport={"width": 375 if mobile else 1440, "height": 900}, color_scheme="dark",
        reduced_motion="reduce", service_workers="block", accept_downloads=False,
    )
    allowed = {core.base_url}
    starts = 0
    armed = False
    blocked, errors = [], []

    async def restrict(route):
        nonlocal starts
        req = route.request
        dest = urlsplit(req.url)
        if f"{dest.scheme}://{dest.netloc}" not in allowed:
            blocked.append("outside")
            await route.abort()
            return
        if req.method not in ("GET", "HEAD") and dest.path.startswith(RUNS):
            if (not armed or starts or dest.path != RUNS or req.method != "POST"
                    or req.post_data_json != {
                        "agent": AGENT, "locale": lang, "playbook": PLAYBOOK, "inputs": {},
                    }):
                blocked.append("unexpected-start")
                await route.abort()
                return
            starts += 1
        await route.continue_()

    try:
        mark("select", locale=lang)
        await context.route("**/*", restrict)
        await context.add_cookies([
            {"name": name, "value": value, "url": core.base_url} for name, value in owner.browser.cookies.items()
        ])
        page = await context.new_page()
        page.set_default_timeout(25_000)
        page.on("pageerror", lambda error: errors.append(type(error).__name__))
        query = urlencode({"org": owner.org_id, "playbook": PLAYBOOK, "lang": lang})
        await page.goto(core.base_url + "/copilot?" + query)
        await expect(page.locator("#cp-playbook")).to_have_value(PLAYBOOK, timeout=25_000)
        await expect(page.locator("#cp-agent")).to_have_value(AGENT)
        mode = page.locator("#cp-mode")
        if await mode.count():
            if await mode.is_enabled():
                await mode.select_option("raw")
            await expect(mode).to_have_value("raw")
        start = page.locator("#cp-start-button")
        await expect(start).to_be_enabled()
        assert not starts and not blocked and await snapshot(db) == before

        mark("launch", locale=lang)
        async with page.expect_response(
            lambda reply: reply.request.method == "POST" and urlsplit(reply.url).path == RUNS
        ) as sent:
            armed = True
            if mobile:
                await start.tap()
            else:
                await start.press("Enter")
        armed = False
        response = await sent.value
        assert response.status == 201 and starts == 1
        mark("playbook", locale=lang)
        results = await complete(core, (await response.json())["id"], owner, other, lang)
        mark("render", locale=lang, passed="playbook")
        prefix = web if mobile else web + "/en"
        case = {"jaryan": tracked, "masir": reading, "jooya": jobs}[PRODUCT]
        await case(page, lang, results, records, prefix)
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        text = await page.locator("#cp-messages").inner_text()
        assert all(value not in text for value in (*CONTACT.values(), NOTE, OTHER_TITLE))
        assert starts == 1 and not errors and not blocked and await snapshot(db) == before
        mark("unchanged", locale=lang, passed="filters")
        mark("detail", locale=lang)
        allowed.add(web)
        if PRODUCT == "jaryan":
            await detail(page, web, prefix, records, lang)
        else:
            await visit_detail(page, db, records, prefix, lang)
        assert starts == 1 and not errors and not blocked and await snapshot(db) == before
        mark("unchanged", locale=lang, passed="detail")
        await check_workspace(page, web, db, records, lang)
        assert starts == 1 and not errors and not blocked and await snapshot(db) == before
    finally:
        await context.close()


async def inspect_pages(core, db, owner, other, records, web):
    mark("browser")
    async with async_playwright() as driver:
        browser = await driver.chromium.launch(executable_path="/usr/bin/chromium", headless=True)
        try:
            for lang in ("en", "fa"):
                await visit(browser, core, db, owner, other, records, web, lang)
        finally:
            await browser.close()

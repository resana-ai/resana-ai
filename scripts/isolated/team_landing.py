"""Follow the signed-in desk as its owner and an invited colleague in real Chromium."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

import pytest
from harness import Core, Person
from playwright.async_api import Locator, Page, expect
from test_guide_navigation import _activate, _diagram, _focus, _journey, _reader, _visit, _zoom
from test_workspace import _member, _owner

from resana_core.i18n import Translator

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="needs Chromium"),
]

OWNER = "Morgan Park"
VIEWER = "Roya Green"


@asynccontextmanager
async def _desk_pair(core: Core) -> AsyncIterator[tuple[Person, Person, str]]:
    owner, org = await _owner(core, OWNER)
    try:
        viewer = await _member(core, owner, org, "viewer", VIEWER)
        try:
            yield owner, viewer, org
        finally:
            await viewer.browser.aclose()
    finally:
        await owner.browser.aclose()


async def _tab_to(page: Page, target: Locator) -> None:
    """Exercise the actual tab sequence, including responsive headers and sidebars."""
    await expect(target).to_be_visible()
    for _ in range(64):
        if await target.evaluate("node => document.activeElement === node"):
            await _focus(target)
            return
        await page.keyboard.press("Tab")
    raise AssertionError("Control was not reachable with Tab")


async def _work_to_profile(page: Page, core: Core, org: str, t: Translator, phone: bool) -> str:
    title = "میز کار" if t.locale == "fa" else "My work"
    await expect(page.locator("main h1")).to_have_text(title)
    await expect(page.get_by_role("search").locator('input[name="org"]')).to_have_value(org)
    await expect(page.locator("#card-meetings a")).to_have_attribute("href", "/account/calendar")
    name = (await page.locator("main header .section-sub bdi").inner_text()).strip()
    assert name.startswith(OWNER)
    menu = page.locator(".topbar details.menu")
    button = menu.locator("summary")
    profile = menu.locator('a[href="/account"]')
    await expect(button).to_have_accessible_name(t("nav.account_menu"))
    await _tab_to(page, button)
    await page.keyboard.press("ArrowDown")
    await _focus(menu.locator('a[href="/home"]'))
    await page.keyboard.press("Tab")
    await _focus(menu.locator('a[href="/search"]'))
    await page.keyboard.press("Tab")
    await _focus(profile)
    await page.keyboard.press("Escape")
    await expect(profile).to_be_hidden()
    await _focus(button)
    if phone:
        await button.tap()
        await profile.tap()
    else:
        for _ in range(3):
            await page.keyboard.press("ArrowDown")
        await _focus(profile)
        await page.keyboard.press("Enter")
    await expect(page).to_have_url(core.base_url + "/account")
    return name


async def _enter_team(
    page: Page, core: Core, desk: str, name: str, role: str, t: Translator, phone: bool
) -> None:
    art = page.locator("main .art-map")
    await _diagram(art, 3)
    await _zoom(page, art, touch=phone)
    await _activate(art.locator('a[href="#teams"]'), touch=phone)
    teams = page.locator("#teams")
    await expect(teams).to_be_focused()
    entry = teams.locator(f'a.job-card[href="{desk}"]')
    await expect(entry.locator("h3")).to_have_text(name)
    await expect(entry.locator(".badge.violet")).to_have_text(t("roles." + role))
    if phone:
        await entry.tap()
    else:
        await page.keyboard.press("Tab")
        await _focus(teams.locator('a[href="/orgs/new"]'))
        await page.keyboard.press("Tab")
        await _focus(entry)
        await page.keyboard.press("Enter")
    await expect(page).to_have_url(core.base_url + desk)
    await expect(page.locator("html")).to_have_attribute("lang", t.locale)
    await expect(page.locator("html")).to_have_attribute("dir", t.dir)
    await expect(page.locator(".desk-intro h1")).to_have_text(name)
    await expect(page.locator(".org-eyebrow")).to_contain_text(t.count("desk.counts.members", 2))
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


async def _roster(page: Page, core: Core, desk: str, role: str, t: Translator, phone: bool) -> None:
    side = page.locator("#sections")
    opener = page.locator(".panel-menu")
    if phone:
        await opener.tap()
        await expect(opener).to_have_attribute("aria-expanded", "true")
    await expect(side.locator(".org-card .faint")).to_have_text(t("roles." + role))
    overview = side.locator(f'a[href="{desk}"]')
    await _tab_to(page, overview)
    # The two menus have different reading orders before their common Members link.
    routes = ["/products", "/members"]
    if role == "owner":
        routes = ["/jobs", "/follow-ups", "/workflows", *routes]
    for suffix in routes:
        await page.keyboard.press("ArrowDown" if phone else "Tab")
        await _focus(side.locator(f'a[href="{desk}{suffix}"]'))
    if phone:
        await page.keyboard.press("Escape")
        await expect(side).to_be_hidden()
        await expect(opener).to_have_attribute("aria-expanded", "false")
        await _focus(opener)
        await opener.tap()
        await side.locator(f'a[href="{desk}/members"]').tap()
    else:
        await page.keyboard.press("Enter")
    await expect(page).to_have_url(core.base_url + desk + "/members")
    await expect(page.locator("main h1")).to_have_text(t("org.members"))
    roster = page.locator("#roster")
    names = roster.locator("tbody tr .person strong")
    await expect(names).to_have_count(2)
    assert set(await names.all_inner_texts()) == {OWNER, VIEWER}
    viewers = roster.locator('a[href="?role=viewer"]')
    if phone:
        await viewers.tap()
    else:
        await _tab_to(page, viewers)
        await page.keyboard.press("Enter")
    await expect(page).to_have_url(core.base_url + desk + "/members?role=viewer")
    await expect(viewers).to_have_attribute("aria-current", "page")
    await expect(names).to_have_count(1)
    await expect(names).to_have_text(VIEWER)
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    # Return by the written link with the picture hidden. Keep actual link geometry.
    art = page.locator("main .art-map")
    await _diagram(art, 3)
    svg = art.locator("svg.iso-scene")
    await svg.evaluate("node => node.style.visibility = 'hidden'")
    await expect(svg).to_be_hidden()
    link = art.locator(f'a[href="{desk}"]')
    await expect(link).to_have_accessible_name("نمای کلی" if t.locale == "fa" else "Overview")
    await _activate(link, touch=phone)
    await expect(page).to_have_url(core.base_url + desk)


async def _landing(core: Core, role: Literal["owner", "viewer"], lang: str, width: int) -> None:
    phone = width == 375
    t = Translator(lang)
    async with (
        _desk_pair(core) as (owner, viewer, org),
        _reader(core, owner if role == "owner" else viewer) as page,
    ):
        desk = f"/orgs/{org}"
        await _visit(page, core, "/home", lang, width)
        name = await _work_to_profile(page, core, org, t, phone)
        await _enter_team(page, core, desk, name, role, t, phone)
        await _roster(page, core, desk, role, t, phone)
        await expect(page.locator(".desk-intro h1")).to_have_text(name)
        # Exercise the distinct text route with the other input mode as well.
        # The Kadr pin leads to its guide, even when the caption opens the inbox.
        svg = page.locator(".scene-figure svg.iso-scene")
        await svg.evaluate("node => node.style.visibility = 'hidden'")
        await expect(svg).to_be_hidden()
        task = desk + "/jobs" if role == "owner" else "/products/kadr"
        stage = page.locator('button[data-stage="kadr"]')
        await _activate(stage, touch=not phone)
        await expect(stage).to_have_attribute("aria-pressed", "true")
        written = page.locator(".scene-note a")
        await expect(written).to_have_attribute("href", task)
        await _activate(written, touch=not phone)
        await expect(page).to_have_url(core.base_url + task)
        if role == "owner":
            await expect(page.locator("main h1")).to_have_text(t("hire.inbox"))
            await expect(page.locator("#role-list")).to_be_visible()
        else:
            await expect(page.locator(".manual-intro h1")).to_be_visible()
            await expect(page.locator("article #step-1")).to_be_visible()
        await _journey(page, core, desk, lang, width)


# Each case uses only the standard Core fixture. The aggregate receipt retains
# the role, locale and viewport even when the runner omits pytest parameter IDs.
async def test_owner_en_375(core: Core) -> None:
    await _landing(core, "owner", "en", 375)


async def test_owner_fa_375(core: Core) -> None:
    await _landing(core, "owner", "fa", 375)


async def test_owner_en_1440(core: Core) -> None:
    await _landing(core, "owner", "en", 1440)


async def test_owner_fa_1440(core: Core) -> None:
    await _landing(core, "owner", "fa", 1440)


async def test_viewer_en_375(core: Core) -> None:
    await _landing(core, "viewer", "en", 375)


async def test_viewer_fa_375(core: Core) -> None:
    await _landing(core, "viewer", "fa", 375)


async def test_viewer_en_1440(core: Core) -> None:
    await _landing(core, "viewer", "en", 1440)


async def test_viewer_fa_1440(core: Core) -> None:
    await _landing(core, "viewer", "fa", 1440)

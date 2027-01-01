"""Collected in the disposable Core checkout to reuse its real signup and browser fixtures."""

import asyncio
import base64
from contextlib import asynccontextmanager
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit
from uuid import UUID

import asyncpg
import httpx
import pytest
from harness import ROOT, _csrf, authorize, sign_up
from sqlalchemy.engine import make_url

from resana_core.registry import expand, load_file

import receipt
from talent_views import inspect_pages

PRODUCT = os.environ["TALENT_NAV_PRODUCT"]
assert PRODUCT in receipt.PRODUCTS
REPO = ROOT.parent / PRODUCT
WEB = "http://127.0.0.1:25584"
API = "http://127.0.0.1:25585"
ADDRESSES = {PRODUCT.upper() + "_WEB_URL": WEB, PRODUCT.upper() + "_API_URL": API}
SOURCE = ROOT / "deploy/products" / (PRODUCT + ".yaml")
TABLES = {
    "vitrin": ("resumes", "resume_versions"),
    "separ": ("cases", "case_documents"),
    "tajrobe": ("question_threads", "mentor_profiles", "offerings", "session_bookings"),
}[PRODUCT]


@pytest.fixture(scope="session")
def manifests(tmp_path_factory):
    directory = tmp_path_factory.mktemp("registry")
    path = directory / SOURCE.name
    path.write_text(expand(SOURCE.read_text(), ADDRESSES))
    api = next(c for c in load_file(path).oidc_clients if c.client_id == PRODUCT + "-api")
    with pytest.MonkeyPatch.context() as patch:
        for key, value in ADDRESSES.items():
            patch.setenv(key, value)
        patch.setenv(api.secret_variable(), secrets.token_urlsafe(36))
        yield directory


@asynccontextmanager
async def process(folder, env, *args):
    child = await asyncio.create_subprocess_exec(
        *args, cwd=folder, env=env, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        yield child
    finally:
        if child.returncode is None:
            child.terminate()
            try:
                await asyncio.wait_for(child.wait(), 8)
            except TimeoutError:
                child.kill()
                await child.wait()
                raise


async def ready(child, address, expected):
    async with httpx.AsyncClient(trust_env=False, timeout=4, follow_redirects=False) as client:
        async with asyncio.timeout(55):
            while child.returncode is None:
                try:
                    if (await client.get(address)).status_code == expected:
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.25)
    raise RuntimeError("service stopped")


@asynccontextmanager
async def application(core):
    settings = core.rt.settings
    issuer = core.base_url
    assert ROOT.parent == Path("/work/src") and issuer == f"http://127.0.0.1:{urlsplit(issuer).port}"
    assert settings.env == "test" and settings.public_url == settings.issuer == issuer
    assert not settings.kafka_bootstrap and not settings.ai_catalog_refresh_hours
    assert not settings.llm_providers and not core.rt.ai.router.configured
    assert (settings.smtp_host, settings.smtp_port) == ("127.0.0.1", 25582)
    assert core.mailpit.api == "http://127.0.0.1:25583"
    spec = (await core.rt.registry()).products[PRODUCT]
    assert spec.api_url == API and spec.mcp["url"] == API + "/mcp/"
    client = next(c for c in load_file(SOURCE).oidc_clients if c.client_id == PRODUCT + "-api")
    url = make_url(settings.database_url)
    assert (url.host, url.port, url.database) == ("127.0.0.1", 25580, "career_core")
    url = url.set(database="career_" + PRODUCT)
    common = {key: os.environ[key] for key in (
        "PATH", "HOME", "LANG", "TZ", "NO_PROXY", "HTTP_PROXY", "HTTPS_PROXY",
    )}
    api_env = {
        **common, **ADDRESSES, "ENVIRONMENT": "test", "ENV": "test",
        "CORE_ISSUER": issuer, "CORE_API_URL": issuer, "CORE_BASE_URL": issuer,
        "CORE_JWKS_URL": issuer + "/.well-known/jwks.json", "CORE_TOKEN_URL": issuer + "/oauth/token",
        "CORE_CLIENT_ID": client.client_id, "CORE_CLIENT_SECRET": os.environ[client.secret_variable()],
        "KAFKA_BOOTSTRAP": "", "REGISTER_WITH_PLATFORM": "false",
        "REDIS_URL": "redis://127.0.0.1:25581/1", "DB_POOL_SIZE": "2", "DB_MAX_OVERFLOW": "1",
        "DATABASE_URL": url.render_as_string(hide_password=False),
    }
    if PRODUCT == "separ":
        api_env["SEPAR_DATA_KEY"] = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    web_env = {
        **common, "ENVIRONMENT": "test", "NODE_ENV": "production", "NEXT_TELEMETRY_DISABLED": "1",
        "APP_URL": WEB, "HOSTNAME": "127.0.0.1", "PORT": "25584", "OIDC_ISSUER": issuer,
        "API_INTERNAL_URL": API, "SESSION_SECRET": secrets.token_hex(32),
    }
    backend = REPO / "apps/api"
    server = REPO / "apps/web/.next/standalone/apps/web"
    python = REPO / ".venv/bin/python"
    db = await asyncpg.connect(url.set(drivername="postgresql").render_as_string(hide_password=False))
    try:
        assert await db.fetchval("select current_database()") == "career_" + PRODUCT
        await db.execute("create extension if not exists pg_trgm")
        module = "separ_api.migrate" if PRODUCT == "separ" else "alembic"
        async with process(backend, api_env, python, "-m", module, "upgrade", "head") as migration:
            assert await asyncio.wait_for(migration.wait(), 120) == 0
        receipt.update(PRODUCT, "api")
        application_name = "separ_api.main:create_app" if PRODUCT == "separ" else PRODUCT + "_api.main:app"
        flags = ("--factory",) if PRODUCT == "separ" else ()
        async with process(backend, api_env, python, "-m", "uvicorn", application_name, *flags,
                           "--host", "127.0.0.1", "--port", "25585", "--no-access-log") as backend_process:
            await ready(backend_process, API + "/readyz", 200)
            receipt.update(PRODUCT, "web")
            async with process(server, web_env, "node", "server.js") as web_process:
                await ready(web_process, WEB + "/api/auth/login?returnTo=" + receipt.LIST[PRODUCT], 307)
                yield db
    finally:
        await db.close()


async def install(core, owner):
    browser = owner.browser
    form = await browser.get("/orgs/new")
    created = await browser.post("/orgs/new", data={"csrf": _csrf(form.text), "name": "Juniper Workshop"})
    assert created.status_code == 303
    org = urlsplit(created.headers["location"]).path.rstrip("/").split("/")[-1]
    assert org.startswith("org_")
    products = f"/orgs/{org}/products"
    token = _csrf((await browser.get(products)).text)
    installed = await browser.post(products + "/" + PRODUCT, data={"csrf": token, "action": "install"})
    assert installed.status_code == 303
    stem = PRODUCT + "." + receipt.LIST[PRODUCT].removeprefix("/")
    owner.token = await authorize(
        core, browser, PRODUCT + "-web", f"openid profile email {stem}:read {stem}:write",
    )
    return org


async def create(http, token, path, body, org=None):
    headers = {"Authorization": "Bearer " + token}
    if org:
        headers["X-Resana-Org"] = org
    response = await http.post("/v1" + path, headers=headers, json=body)
    if response.status_code != 201:
        receipt.update(PRODUCT, "fixture", api_status=response.status_code)
        raise AssertionError("record-not-created")
    return str(UUID(response.json()["id"]))


async def free_question_offer(core, http, owner):
    mentor = await sign_up(
        core, "Mina Bell", client_id="tajrobe-web",
        scope="openid profile email tajrobe.mentor:read tajrobe.mentor:write",
    )
    try:
        assert mentor.user_id != owner.user_id
        await create(http, mentor.token, "/mentors/me", {
            "display_name": "Mina Bell", "headline": "Interview practice for engineers",
            "industry": "Engineering", "bio": "Prepare project examples for a technical interview.",
        })
        return await create(http, mentor.token, "/offerings", {
            "offering_type": "short_question", "title": "Interview practice",
            "description": "Ask one written question about an interview.",
            "is_free": True, "price_toman": 0,
        })
    finally:
        await mentor.browser.aclose()


async def seed(core, owner, org):
    # Two distinct local records allow search and reset to be checked in both directions.
    titles = {
        "vitrin": ("Bridge design engineer", "مدیر پروژه ساخت"),
        "separ": ("Bridge design offer", "پیشنهاد پروژه ساخت"),
        "tajrobe": ("How do I explain bridge design in an interview?", "چطور پروژه ساخت را در مصاحبه معرفی کنم؟"),
    }[PRODUCT]
    records = {}
    async with httpx.AsyncClient(base_url=API, trust_env=False, timeout=20) as http:
        if PRODUCT == "tajrobe":
            offering = await free_question_offer(core, http, owner)
        for title in titles:
            if PRODUCT == "tajrobe":
                body = {"offering_id": offering, "question_text": title}
            else:
                body = {"title": title}
                if PRODUCT == "separ":
                    body["kind"] = "offer"
            identifier = await create(http, owner.token, receipt.LIST[PRODUCT], body, org)
            records[identifier] = title
    assert len(records) == 2
    return records


@pytest.mark.anyio
async def test_talent_navigation(core):
    receipt.update(PRODUCT, "migrations")
    async with application(core) as db:
        receipt.update(PRODUCT, "signup")
        owner = await sign_up(core, "June Wells", client_id=PRODUCT + "-web")
        try:
            receipt.update(PRODUCT, "install-product")
            org = await install(core, owner)
            receipt.update(PRODUCT, "fixture")
            records = await seed(core, owner, org)

            async def snapshot():
                return [await db.fetch("select * from " + table + " order by id") for table in TABLES]

            before = await snapshot()
            assert {str(row["id"]) for row in before[0]} == set(records)
            if PRODUCT == "tajrobe":
                assert all(row["price_toman"] == 0 and row["status"] == "pending" for row in before[0])
                assert not before[-1]

            async def unchanged():
                assert await snapshot() == before

            changes = await inspect_pages(PRODUCT, core.base_url, WEB, owner, records, unchanged)
            await unchanged()
            receipt.update(PRODUCT, "unchanged", locale_changes=changes)
        finally:
            await owner.browser.aclose()

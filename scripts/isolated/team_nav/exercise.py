"""Collected in the disposable Core checkout to reuse its real signup and browser fixtures."""

import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import httpx
import pytest
from harness import ROOT, authorize, new_org, sign_up
from sqlalchemy.engine import make_url

from resana_core.registry import expand, load_file

import receipt
from team_views import inspect_pages

PRODUCT = os.environ["TEAM_NAV_PRODUCT"]
assert PRODUCT in receipt.PRODUCTS
REPO = ROOT.parent / PRODUCT
WEB = "http://127.0.0.1:25584"
API = "http://127.0.0.1:25585"
ADDRESSES = {PRODUCT.upper() + "_WEB_URL": WEB, PRODUCT.upper() + "_API_URL": API}
if PRODUCT == "fori":
    ADDRESSES["FORI_BOT_URL"] = "http://127.0.0.1:25586"
SOURCE = ROOT / "deploy/products" / (PRODUCT + ".yaml")
TABLES = {
    "fori": ("branches", "requisitions"),
    "moaref": ("referable_jobs", "programs"),
}[PRODUCT]
SETUP = {
    "fori": "fori.branches:write fori.branches:read",
    "moaref": "moaref.programs:write moaref.programs:read moaref.jobs:write moaref.jobs:read",
}[PRODUCT]
READ = {
    "fori": ("fori.profile:read fori.branches:read fori.requisitions:read fori.openings:read "
             "fori.reports:read fori.settings:read"),
    "moaref": ("moaref.programs:read moaref.jobs:read moaref.members:read moaref.referrals:read "
               "moaref.me:read moaref.settings:read moaref.reports:read moaref.rewards:read"),
}[PRODUCT]


@pytest.fixture(scope="session")
def manifests(tmp_path_factory):
    directory = tmp_path_factory.mktemp("registry")
    path = directory / SOURCE.name
    path.write_text(expand(SOURCE.read_text(), ADDRESSES))
    with pytest.MonkeyPatch.context() as patch:
        for key, value in ADDRESSES.items():
            patch.setenv(key, value)
        for client in load_file(path).oidc_clients:
            if client.client_id in (PRODUCT + "-api", "fori-bot"):
                patch.setenv(client.secret_variable(), secrets.token_urlsafe(36))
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
    assert spec.api_url == API and spec.public_url == WEB and spec.mcp["url"] == API + "/mcp"
    client = next(c for c in load_file(SOURCE).oidc_clients if c.client_id == PRODUCT + "-api")
    url = make_url(settings.database_url)
    assert (url.host, url.port, url.database) == ("127.0.0.1", 25580, "career_core")
    url = url.set(database="career_" + PRODUCT)
    common = {key: os.environ[key] for key in (
        "PATH", "HOME", "LANG", "TZ", "NO_PROXY", "HTTP_PROXY", "HTTPS_PROXY",
    )}
    prefix = PRODUCT.upper() + "_"
    api_config = {
        "DATABASE_URL": url.render_as_string(hide_password=False),
        "ENV": "test", "SECRET_KEY": secrets.token_urlsafe(50), "AI_ENABLED": "false",
        "OIDC_ISSUER": issuer, "OIDC_JWKS_URL": issuer + "/.well-known/jwks.json",
        "PUBLIC_URL": API, "WEB_URL": WEB, "MANAGER_URL": WEB, "PLATFORM_MODE": "http",
        "APPLY_URL": WEB, "SHARE_URL": WEB,
        "PLATFORM_API_URL": issuer + "/platform/v1", "PLATFORM_TOKEN_URL": issuer + "/oauth/token",
        "PLATFORM_CLIENT_ID": client.client_id, "PLATFORM_CLIENT_SECRET": os.environ[client.secret_variable()],
        "REDIS_URL": "redis://127.0.0.1:25581/1",
    }
    api_env = {**common, **{prefix + k: v for k, v in api_config.items()}}
    web_env = {
        **common, "ENVIRONMENT": "test", "NODE_ENV": "production", "NEXT_TELEMETRY_DISABLED": "1",
        "APP_URL": WEB, "HOSTNAME": "127.0.0.1", "PORT": "25584", "OIDC_ISSUER": issuer,
        "OIDC_PUBLIC_ISSUER": issuer, "RESANA_CORE_URL": issuer, "OIDC_SCOPES": "openid profile " + READ,
        "API_INTERNAL_URL": API, "SESSION_SECRET": secrets.token_hex(32),
    }
    app = receipt.APP[PRODUCT]
    server = REPO / "apps" / app / ".next/standalone/apps" / app
    python = REPO / ".venv/bin/python"
    db = await asyncpg.connect(url.set(drivername="postgresql").render_as_string(hide_password=False))
    try:
        assert await db.fetchval("select current_database()") == "career_" + PRODUCT
        async with process(REPO, api_env, python, "-m", PRODUCT + "_api.migrate", "upgrade", "head") as migration:
            assert await asyncio.wait_for(migration.wait(), 120) == 0
        # Only migrations and read-only snapshots use the cluster administrator.
        receipt.update(PRODUCT, "app-role")
        password = secrets.token_hex(32)
        await db.execute(f"""
            CREATE ROLE team_nav_app LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD '{password}';
            GRANT USAGE ON SCHEMA public TO team_nav_app;
            GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO team_nav_app;
            GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO team_nav_app
        """)
        rights = await db.fetchrow("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname='team_nav_app'")
        assert rights and not any(rights)
        app_url = url.set(username="team_nav_app", password=password)
        api_env[prefix + "DATABASE_URL"] = app_url.render_as_string(hide_password=False)
        receipt.update(PRODUCT, "api")
        async with process(REPO, api_env, python, "-m", "uvicorn", PRODUCT + "_api.main:create_app", "--factory",
                           "--host", "127.0.0.1", "--port", "25585", "--no-access-log") as backend:
            await ready(backend, API + "/readyz", 200)
            receipt.update(PRODUCT, "web")
            async with process(server, web_env, "node", "server.js") as web_process:
                await ready(web_process, WEB + "/api/auth/login?returnTo=" + receipt.LIST[PRODUCT], 307)
                yield db
    finally:
        await db.close()


async def seed(owner, org):
    async def create(kind, body):
        response = await http.post("/v1/" + kind, headers={"Idempotency-Key": str(uuid4())}, json=body)
        if response.status_code not in (200, 201):
            receipt.update(PRODUCT, "fixture", api_status=response.status_code, entity=kind)
            raise AssertionError("record-not-created")
        result = response.json()
        assert result["id"]
        return result

    records = {}
    headers = {**owner.auth(), "X-Resana-Org": org}
    async with httpx.AsyncClient(base_url=API, headers=headers, trust_env=False, timeout=20) as http:
        if PRODUCT == "fori":
            for code, name in (("GARDEN", "Bridge Market"), ("CANAL", "فروشگاه بهار")):
                branch = await create("branches", {
                    "name": name, "code": code, "city": "Tehran", "district": "West",
                    "address_text": "Garden Square, main hall",
                })
                assert branch["name"] == name
                records[str(branch["id"])] = name
        else:
            program = await create("programs", {"name": "Employee referrals"})
            for title in ("Bridge design lead", "پژوهشگر بهار"):
                job = await create("jobs", {
                    "program_id": program["id"], "title": title, "department": "Design",
                    "city": "Tehran", "remote": True, "status": "draft",
                    "summary": "Design the first week of a new customer’s journey.",
                })
                assert job["status"] == "draft" and job["title"] == title
                records[str(job["id"])] = title
    assert len(records) == 2
    return records


@pytest.mark.anyio
async def test_team_navigation(core):
    receipt.update(PRODUCT, "migrations")
    async with application(core) as db:
        receipt.update(PRODUCT, "signup")
        owner = await sign_up(
            core, "June Wells", client_id=PRODUCT, scope="openid profile email core.me:read core.orgs:write",
        )
        try:
            receipt.update(PRODUCT, "install-product")
            org = await new_org(core, owner, "Juniper Workshop", install=False)
            installed = await core.http.put("/platform/v1/orgs/" + org + "/products/" + PRODUCT, headers=owner.auth())
            assert installed.status_code in (200, 201)
            owner.token = await authorize(core, owner.browser, PRODUCT, "openid profile email " + SETUP)
            receipt.update(PRODUCT, "fixture")
            records = await seed(owner, org)

            async def snapshot():
                return [await db.fetch("select * from " + table + " order by id") for table in TABLES]

            before = await snapshot()
            assert {str(row["id"]) for row in before[0]} == set(records)
            if PRODUCT == "moaref":
                assert all(row["status"] == "draft" for row in before[0])
                assert len(before[1]) == 1
            else:
                assert not before[1]

            async def unchanged():
                assert await snapshot() == before

            changes = await inspect_pages(PRODUCT, core.base_url, WEB, owner, records, unchanged)
            await unchanged()
            receipt.update(PRODUCT, "unchanged", locale_changes=changes)
        finally:
            await owner.browser.aclose()

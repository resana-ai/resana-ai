"""Collect under Core's integration tests to use its live app, SMTP and model counter."""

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
from sqlalchemy import text
from sqlalchemy.engine import make_url

from harness import _csrf, authorize
from resana_core.registry import expand, load_file
from shared_nav import CORE, PRODUCTS, ROOT, checkpoint
from shared_views import inspect_workspace

PRODUCT = os.environ["SHARED_NAV_PRODUCT"]
assert PRODUCT in PRODUCTS
PORTAL = os.environ.get("SHARED_NAV_PORTAL") == "1"
assert not PORTAL or PRODUCT == "tik"
NOTICE = os.environ.get("SHARED_NAV_NOTICE") == "1"
assert not NOTICE or PORTAL
REPO = ROOT / PRODUCT
CLIENT = PRODUCT + "-web"
SERVICE = "tik" if PRODUCT == "tik" else "vaght-api"
WEB = "http://127.0.0.1:25484"
API = "http://127.0.0.1:25485"
SOURCE = CORE / "deploy/products" / f"{PRODUCT}.yaml"
PREFIX = PRODUCT.upper() + "_"
SERVICE_KEY = secrets.token_urlsafe(36)


@pytest.fixture(scope="session")
def manifests(tmp_path_factory):
    urls = {PREFIX + "WEB_URL": WEB, PREFIX + "API_URL": API}
    if PRODUCT == "tik":
        urls["TIK_PORTAL_URL"] = "http://127.0.0.1:25486"
    directory = tmp_path_factory.mktemp("registry")
    manifest = directory / SOURCE.name
    manifest.write_text(expand(SOURCE.read_text(), urls))
    spec = load_file(manifest)
    service, = [s for s in spec.oidc_clients if s.client_id == SERVICE]
    with pytest.MonkeyPatch.context() as patch:
        for key, value in urls.items():
            patch.setenv(key, value)
        patch.setenv(service.secret_variable(), SERVICE_KEY)
        yield directory


def mark(phase):
    checkpoint("notice" if NOTICE else "candidate" if PORTAL else PRODUCT, phase)


def safe_env():
    return {key: os.environ[key] for key in ("PATH", "HOME", "LANG", "TZ", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY")}


@asynccontextmanager
async def server(folder, env, health, *args):
    child = await asyncio.create_subprocess_exec(
        *args, cwd=folder, env={**safe_env(), **env},
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        if health is None:
            assert await asyncio.wait_for(child.wait(), 100) == 0
        else:
            async with httpx.AsyncClient(trust_env=False, timeout=3) as probe:
                for _ in range(130):
                    assert child.returncode is None
                    try:
                        if (await probe.get(health)).status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(0.25)
                else:
                    raise TimeoutError("readiness")
        yield
    finally:
        if child.returncode is None:
            child.terminate()
            try:
                await asyncio.wait_for(child.wait(), 6)
            except TimeoutError:
                child.kill()
                await child.wait()
                raise


def database_url(url):
    return url.render_as_string(hide_password=False)


@asynccontextmanager
async def application(core):
    config = core.rt.settings
    assert config.env == "test" and config.public_url == config.issuer == core.base_url
    assert core.base_url == f"http://127.0.0.1:{urlsplit(core.base_url).port}"
    assert not config.kafka_bootstrap and not config.ai_catalog_refresh_hours
    assert not config.llm_providers and not core.rt.ai.router.configured
    assert (core.mailpit.smtp_host, core.mailpit.smtp_port) == ("127.0.0.1", 25482)
    assert core.mailpit.api == "http://127.0.0.1:25483"
    assert (await core.rt.registry()).products[PRODUCT].api_url == API
    url = make_url(config.database_url)
    assert (url.host, url.port, url.database) == ("127.0.0.1", 25480, "test_resana_core_workflows")
    # One temporary cluster for this product. Run migrations as owner and
    # serve user requests as the application role used in the product tests.
    mark("migrate")
    admin = await asyncpg.connect(database_url(url.set(drivername="postgresql")))
    try:
        await admin.execute("CREATE DATABASE test_workspace")
    finally:
        await admin.close()
    owner = url.set(database="test_workspace")
    python = REPO / ".venv/bin/python"
    async with server(REPO, {PREFIX + "DATABASE_URL": database_url(owner)}, None,
                      python, "-m", PRODUCT + "_api.migrate", "upgrade", "head"):
        pass
    password = secrets.token_hex(24)
    db = await asyncpg.connect(database_url(owner.set(drivername="postgresql")))
    try:
        await db.execute(f"CREATE ROLE nav_app LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS")
        await db.execute("GRANT USAGE ON SCHEMA public TO nav_app")
        await db.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO nav_app")
        await db.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO nav_app")
    finally:
        await db.close()
    settings = {
        "DATABASE_URL": database_url(owner.set(username="nav_app", password=password)),
        "ENV": "test", "SECRET_KEY": secrets.token_urlsafe(48), "PUBLIC_URL": WEB, "WEB_URL": WEB,
        "REDIS_URL": "redis://127.0.0.1:25481/1", "CORE_REGISTER": "false",
        "OIDC_ISSUER": core.base_url, "OIDC_JWKS_URL": core.base_url + "/.well-known/jwks.json",
        "PLATFORM_MODE": "http", "PLATFORM_API_URL": core.base_url + "/platform/v1",
        "PLATFORM_TOKEN_URL": core.base_url + "/oauth/token", "PLATFORM_CLIENT_ID": SERVICE,
        "PLATFORM_CLIENT_SECRET": SERVICE_KEY,
    }
    if PRODUCT == "tik":
        settings.update(PORTAL_URL=os.environ["TIK_PORTAL_URL"], ISSUER_HOST=urlsplit(WEB).netloc,
                        CREDENTIALS_BASE_URL=WEB + "/api", VERIFICATION_ENABLED="false",
                        ALLOW_SANDBOX_PROVIDERS="false")
        if PORTAL:
            # Use Tik's test-only list of available check types to issue invitations.
            # No checks worker, live verification, registry calls or document submission.
            assert settings["ENV"] == "test" and settings["PORTAL_URL"] == "http://127.0.0.1:25486"
            del settings["ALLOW_SANDBOX_PROVIDERS"]
    mark("api")
    async with server(REPO, {PREFIX + k: v for k, v in settings.items()}, API + "/readyz",
                      python, "-m", "uvicorn", PRODUCT + "_api.main:create_app", "--factory",
                      "--host", "127.0.0.1", "--port", "25485", "--no-access-log"):
        web_env = {
            "APP_URL": WEB, "API_INTERNAL_URL": API, "PORT": "25484", "HOSTNAME": "127.0.0.1",
            "SESSION_SECRET": secrets.token_hex(32), "NEXT_TELEMETRY_DISABLED": "1",
            "OIDC_ISSUER": core.base_url, "OIDC_PUBLIC_ISSUER": core.base_url,
            "RESANA_CORE_URL": core.base_url, "RESANA_COPILOT_URL": core.base_url + "/copilot",
            "ENVIRONMENT": "test", "NODE_ENV": "production",
        }
        if PORTAL:
            mark("portal")
            public = settings["PORTAL_URL"]
            portal_env = dict(web_env, APP_URL=public, WEB_URL=WEB, PORT="25486")
            async with server(REPO / "apps/portal/.next/standalone/apps/portal",
                              portal_env, public + "/api/healthz", "node", "server.js"):
                if NOTICE:
                    mark("candidate-web")
                    web_env["SESSION_SECRET"] = secrets.token_hex(32)
                    async with server(REPO / "apps/web/.next/standalone/apps/web",
                                      web_env, WEB + "/api/healthz", "node", "server.js"):
                        yield
                    return
                yield
            return
        mark("web")
        async with server(REPO / "apps/web/.next/standalone/apps/web", web_env, WEB + "/api/healthz",
                          "node", "server.js"):
            yield


@asynccontextmanager
async def account(core, email, password, name):
    async with httpx.AsyncClient(base_url=core.base_url, trust_env=False, timeout=30) as http:
        async def form(path, **fields):
            page = await http.get(path)
            assert page.status_code == 200
            return await http.post(path, data={"csrf": _csrf(page.text), **fields})

        mark("signup")
        sent = await form("/signup", name=name, email=email, password=password, accept="yes")
        assert sent.status_code == 200
        await core.deliver_mail()
        checked = await http.post("/signin/code/verify", data={
            "email": email, "code": await core.mailpit.code_for(email), "purpose": "verify",
            "csrf": _csrf(sent.text),
        })
        assert checked.status_code in (302, 303)
        yield http, form


async def workspace(core, email, password):
    """Use Core's forms to provision a local owner. Each browser signs in independently."""
    async with account(core, email, password, "Studio Planner") as (http, form):
        mark("workspace")
        created = await form("/orgs/new", name="Studio Calendar")
        assert created.status_code == 303
        org = urlsplit(created.headers["location"]).path.rstrip("/").split("/")[-1]
        assert org.startswith("org_")
        path = f"/orgs/{org}/products"
        installed = await http.post(path + "/" + PRODUCT, data={
            "csrf": _csrf((await http.get(path)).text), "action": "install",
        })
        assert installed.status_code == 303
        scope = {
            "tik": "tik.org:write tik.packages:read",
            "vaght": "vaght.event_types:write vaght.event_types:read vaght.schedules:write vaght.schedules:read",
        }[PRODUCT]
        if PORTAL:
            scope = "tik.requests:read tik.requests:write"
        token = await authorize(core, http, CLIENT, "openid profile email " + scope)
        return {"Authorization": "Bearer " + token, "X-Resana-Org": org}


async def seed(api):
    async def create(path, **body):
        response = await api.post("/v1/" + path, headers={"Idempotency-Key": str(uuid4())}, json=body)
        assert response.status_code in (200, 201)
        return response.json()

    if PRODUCT == "tik":
        first = await create("org/packages", lang="en", name_en="Studio leads", name_fa="سرپرستان استودیو",
                             checks=[{"type": "employment", "count": 2}])
        second = await create("org/packages", lang="en", name_en="Editing team", name_fa="تیم تدوین",
                              checks=[{"type": "degree"}])
        assert first["custom"] and second["custom"]
    else:
        await create("host", username="studioplanner", display_name="Studio Planner", time_zone="Asia/Tehran")
        first = await create("event-types", slug="studio-review", title="Studio review", durations=[45],
                             status="active", locations=[{"kind": "phone", "phone_by": "host"}])
        # A free host has one active slot. Verify the limit before creating the
        # second, archived event. Both records still appear in the full list.
        extra = {"slug": "edit-room", "title": "Editing team", "durations": [30],
                 "locations": [{"kind": "phone", "phone_by": "host"}]}
        limit = await api.post("/v1/event-types", headers={"Idempotency-Key": str(uuid4())},
                               json={**extra, "status": "active"})
        checkpoint(PRODUCT, "free-limit", second_active_status=limit.status_code)
        assert limit.status_code == 402 and "plan-limit-reached" in limit.text
        second = await create("event-types", status="archived", **extra)
    assert first["id"] != second["id"] and first["status"] == "active"
    assert second["status"] == ("active" if PRODUCT == "tik" else "archived")
    return first, second


async def records(api):
    response = await api.get("/v1/org/packages" if PRODUCT == "tik" else "/v1/event-types")
    assert response.status_code == 200
    return {item["id"]: item for item in response.json()["items"]}


@pytest.mark.anyio
async def test_signed_navigation(core):
    async with application(core):
        email = secrets.token_hex(6) + "@resana.test"
        password = secrets.token_urlsafe(22) + "Aa1!"
        headers = await workspace(core, email, password)
        async with httpx.AsyncClient(base_url=API, headers=headers, trust_env=False, timeout=30) as api:
            mark("fixtures")
            first, second = await seed(api)
            before = await records(api)
            assert {first["id"], second["id"]} <= before.keys()
            passed = await inspect_workspace(PRODUCT, REPO, core.base_url, WEB, email, password, first, second)
            mark("verify-state")
            assert await records(api) == before
            async with core.rt.sessionmaker() as session:
                for table in ("agent_runs", "ai_calls"):
                    assert not await session.scalar(text(f"select count(*) from platform.{table}"))
            assert not core.rt.ai.router.configured
            mark("unchanged")
            assert passed

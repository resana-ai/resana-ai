"""Collect under Core's integration tests to use its live app, SMTP and model counter."""

import asyncio
from contextlib import asynccontextmanager
import os
import secrets
from urllib.parse import urlsplit

import asyncpg
import httpx
import pytest
from sqlalchemy.engine import make_url

from harness import ROOT, sign_up
from resana_core.registry import expand, load_file
import receipt
from guest_views import exercise_devices

PRODUCT = os.environ["GUEST_NAV_PRODUCT"]
assert PRODUCT in receipt.PRODUCTS
REPO = ROOT.parent / PRODUCT
CLIENT = PRODUCT + "-web"
SERVICE = PRODUCT + "-api"
WEB = "http://127.0.0.1:25584"
API = "http://127.0.0.1:25585"
EXTRA = "http://127.0.0.1:25586"
SIDE = {"tavan": "player", "sohbat": "room"}[PRODUCT]
SOURCE = ROOT / "deploy/products" / f"{PRODUCT}.yaml"
PREFIX = PRODUCT.upper() + "_"
SERVICE_KEY = secrets.token_urlsafe(36)


@pytest.fixture(scope="session")
def manifests(tmp_path_factory):
    urls = {PREFIX + "WEB_URL": WEB, PREFIX + "API_URL": API}
    if PRODUCT == "tavan":
        urls["TAVAN_PLAYER_URL"] = EXTRA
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
    receipt.update(PRODUCT, phase)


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
    assert (core.mailpit.smtp_host, core.mailpit.smtp_port) == ("127.0.0.1", 25582)
    assert core.mailpit.api == "http://127.0.0.1:25583"
    assert (await core.rt.registry()).products[PRODUCT].api_url == API
    url = make_url(config.database_url)
    assert (url.host, url.port, url.database) == ("127.0.0.1", 25580, "career_core")
    assert str(ROOT.parent) == "/work/src"
    owner = url.set(database="career_" + PRODUCT)
    python = REPO / ".venv/bin/python"
    settings = {
        "DATABASE_URL": database_url(owner), "ENV": "test", "SECRET_KEY": secrets.token_urlsafe(48),
        "PUBLIC_URL": WEB, "WEB_URL": WEB, "REDIS_URL": "redis://127.0.0.1:25581/1",
        "CORE_REGISTER": "false", "OIDC_ISSUER": core.base_url,
        "OIDC_JWKS_URL": core.base_url + "/.well-known/jwks.json", "PLATFORM_MODE": "http",
        "PLATFORM_API_URL": core.base_url + "/platform/v1", "PLATFORM_CLIENT_ID": SERVICE,
        "PLATFORM_TOKEN_URL": core.base_url + "/oauth/token", "PLATFORM_CLIENT_SECRET": SERVICE_KEY,
        "DB_POOL_SIZE": "3", "DB_MAX_OVERFLOW": "1",
    }
    if PRODUCT == "tavan":
        settings.update(SANDBOX_MODE="off", PLAYER_URL=os.environ["TAVAN_PLAYER_URL"])
    if PRODUCT == "sohbat":
        settings.update(ROOM_URL=EXTRA, SPEECH_ENABLED="false")

    async def run(module, *args, **extra):
        env = {PREFIX + k: v for k, v in settings.items()}
        async with server(REPO, {**env, **extra}, None, python, "-m", module, *args):
            pass

    mark("migration")
    await run(PRODUCT + "_api.migrate", "upgrade", "head")
    if PRODUCT == "tavan":
        mark("library")
        await run("tavan_grader.migrate", "upgrade", "head", TAVAN_GRADER_DATABASE_URL=database_url(owner))
        await run("tavan_api.seed")
    db = await asyncpg.connect(database_url(owner.set(drivername="postgresql")))
    try:
        assert await db.fetchval("select current_database()") == "career_" + PRODUCT
        mark("application-role")
        password = secrets.token_hex(24)
        await db.execute(f"CREATE ROLE guest_app LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS")
        schemas = {
            "tavan": ("tavan_api", "tavan_grader"), "sohbat": ("public",),
        }
        for schema in schemas[PRODUCT]:
            await db.execute(f"GRANT USAGE ON SCHEMA {schema} TO guest_app")
            await db.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {schema} TO guest_app")
            await db.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {schema} TO guest_app")
        settings["DATABASE_URL"] = database_url(owner.set(username="guest_app", password=password))
        await db.execute("SET default_transaction_read_only = on")
        mark("api")
        async with server(REPO, {PREFIX + k: v for k, v in settings.items()}, API + "/readyz",
                          python, "-m", "uvicorn", PRODUCT + "_api.main:create_app", "--factory",
                          "--host", "127.0.0.1", "--port", "25585", "--no-access-log"):
            web_env = {
                "APP_URL": WEB, "API_INTERNAL_URL": API, "PORT": "25584", "HOSTNAME": "127.0.0.1",
                "SESSION_SECRET": secrets.token_hex(32), "NEXT_TELEMETRY_DISABLED": "1",
                "OIDC_ISSUER": core.base_url, "OIDC_PUBLIC_ISSUER": core.base_url,
                "RESANA_CORE_URL": core.base_url, "RESANA_COPILOT_URL": core.base_url + "/copilot",
                "PUBLIC_API_URL": API, "PLAYER_URL": EXTRA,
                "ROOM_URL": EXTRA, "ENVIRONMENT": "test", "NODE_ENV": "production",
            }
            mark("web")
            async with server(REPO / "apps/web/.next/standalone/apps/web", web_env, WEB + "/api/healthz",
                              "node", "server.js"):
                mark(SIDE)
                side_env = {
                    **web_env, "APP_URL": EXTRA, "WEB_URL": WEB, "PORT": "25586",
                    "SESSION_SECRET": secrets.token_hex(32),
                }
                if PRODUCT == "sohbat":
                    # panelUrl permits a loopback return only in the local development profile.
                    side_env["ENVIRONMENT"] = "development"
                async with server(REPO / f"apps/{SIDE}/.next/standalone/apps/{SIDE}",
                                  side_env, EXTRA + "/api/healthz", "node", "server.js"):
                    async with worker(python, core.base_url, settings["REDIS_URL"]):
                        yield db
    finally:
        await db.close()


@asynccontextmanager
async def worker(python, issuer, bus):
    if PRODUCT == "tavan":
        yield
        return
    mark("conductor")
    env = {
        **safe_env(), "SOHBAT_LOCAL_API": API, "SOHBAT_LOCAL_ISSUER": issuer,
        "SOHBAT_LOCAL_CLIENT": SERVICE_KEY, "SOHBAT_LOCAL_BUS": bus,
    }
    proc = await asyncio.create_subprocess_exec(
        python, "/work/job/guest_nav/conductor.py", cwd=REPO, env=env,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        yield
        assert proc.returncode is None, "conductor stopped"
    finally:
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 6)
            except TimeoutError:
                proc.kill()
                await proc.wait()
                raise


@pytest.mark.anyio
async def test_guest_nav(core):
    async with application(core) as db:
        @asynccontextmanager
        async def participant():
            mark("signup")
            actor = await sign_up(core, "Garden Planner", client_id=CLIENT)
            try:
                yield actor
            finally:
                await actor.browser.aclose()

        await exercise_devices(PRODUCT, REPO, core.base_url, WEB, EXTRA, db, participant)
        mark("checked")
        receipt.require_views(PRODUCT)

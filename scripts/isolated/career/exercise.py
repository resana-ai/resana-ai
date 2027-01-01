"""One synthetic exercise, collected with Core's public integration fixtures."""

import asyncio
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg
import httpx
import pytest
from harness import ROOT, _csrf, authorize, sign_up
from sqlalchemy import text
from sqlalchemy.engine import make_url

from resana_core.registry import expand, load_file

from flows import prepare
from paired import clarify, mixed_tracker, quiet_hours
from progress import mark
from views import inspect_pages
from product_build import web_site

PRODUCT = os.environ["CAREER_PRODUCT"]
REPO = ROOT.parent / PRODUCT
BACKEND, ASGI = {
    "masir": ("masir-api", "masir_api.main:app"),
    "jaryan": ("services/jaryan-api", "app.main:app"),
    "jooya": (".", "jooya_api.main:app"),
}[PRODUCT]
WEB = "http://127.0.0.1:25584"
API = "http://127.0.0.1:25585"
ADDRESSES = {PRODUCT.upper() + "_WEB_URL": WEB, PRODUCT.upper() + "_API_URL": API}
SOURCE = ROOT / "deploy/products" / (PRODUCT + ".yaml")


@pytest.fixture(scope="session")
def manifests(tmp_path_factory):
    """Register only this product, with its usual scopes and local redirect origins."""
    directory = tmp_path_factory.mktemp("registry")
    manifest = directory / SOURCE.name
    manifest.write_text(expand(SOURCE.read_text(), ADDRESSES))
    spec = load_file(manifest)
    api = next(c for c in spec.oidc_clients if c.client_id == PRODUCT + "-api")
    with pytest.MonkeyPatch.context() as patch:
        for key, value in ADDRESSES.items():
            patch.setenv(key, value)
        patch.setenv(api.secret_variable(), secrets.token_urlsafe(36))
        yield directory


@asynccontextmanager
async def account(core, name):
    user = await sign_up(core, name, client_id=PRODUCT + "-web")
    try:
        http = user.browser
        user.token = await authorize(
            core, http, core.rt.settings.copilot_client_id, redirect=core.base_url + "/copilot/callback",
        )
        csrf = _csrf((await http.get("/orgs/new")).text)
        created = await http.post("/orgs/new", data={"csrf": csrf, "name": name + " " + secrets.token_hex(4)})
        assert created.status_code == 303
        user.org_id = urlsplit(created.headers["location"]).path.rstrip("/").split("/")[-1]
        assert user.org_id.startswith("org_")
        products = f"/orgs/{user.org_id}/products"
        csrf = _csrf((await http.get(products)).text)
        installed = await http.post(products + "/" + PRODUCT, data={"csrf": csrf, "action": "install"})
        assert installed.status_code == 303
        me = await http.get("/platform/v1/me", headers=user.auth())
        assert me.status_code == 200
        assert me.json().get("sub", me.json().get("id")) == user.user_id
        yield user
    finally:
        await user.browser.aclose()


@asynccontextmanager
async def process(project, environment, *args):
    child = await asyncio.create_subprocess_exec(
        *args, cwd=project, env=environment, stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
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


async def ready(child, address, code):
    async with httpx.AsyncClient(trust_env=False, timeout=4, follow_redirects=False) as client:
        for _ in range(100):
            assert child.returncode is None
            try:
                if (await client.get(address)).status_code == code:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.3)
    raise TimeoutError("service did not become ready")


def basic_env():
    return {key: os.environ[key] for key in (
        "PATH", "HOME", "LANG", "TZ", "NO_PROXY", "HTTP_PROXY", "HTTPS_PROXY",
    )}


@asynccontextmanager
async def product_api(core):
    config = core.rt.settings
    assert ROOT.parent == Path("/work/src") and not (REPO / BACKEND / ".env").exists()
    assert core.base_url == f"http://127.0.0.1:{urlsplit(core.base_url).port}"
    assert config.env == "test" and config.public_url == config.issuer == core.base_url
    assert not config.kafka_bootstrap and not config.ai_catalog_refresh_hours
    assert not config.llm_providers and not core.rt.ai.router.configured
    assert (config.smtp_host, config.smtp_port) == ("127.0.0.1", 25582)
    assert core.mailpit.api == "http://127.0.0.1:25583"
    spec = (await core.rt.registry()).products[PRODUCT]
    assert spec.api_url == API and spec.mcp["url"] == API + "/mcp/" and spec.mcp["audience"] == PRODUCT
    api = next(c for c in load_file(SOURCE).oidc_clients if c.client_id == PRODUCT + "-api")
    url = make_url(config.database_url)
    assert (url.host, url.port, url.database) == ("127.0.0.1", 25580, "career_core")
    url = url.set(database="career_" + PRODUCT)
    env = {
        **basic_env(), **ADDRESSES, "ENVIRONMENT": "test", "ENV": "test",
        "APP_URL": WEB, "PUBLIC_WEB_URL": WEB, "PUBLIC_API_URL": API, "API_INTERNAL_URL": API,
        "CORE_ISSUER": core.base_url, "CORE_API_URL": core.base_url,
        "CORE_JWKS_URL": core.base_url + "/.well-known/jwks.json",
        "CORE_CLIENT_ID": api.client_id, "CORE_CLIENT_SECRET": os.environ[api.secret_variable()],
        "SESSION_SECRET": secrets.token_hex(32), "KAFKA_BOOTSTRAP": "", "OPENSEARCH_URL": "",
        "JOOYA_AI_ENABLED": "false", "MASIR_AI_ENABLED": "false", "REGISTER_WITH_PLATFORM": "false",
        "REDIS_URL": "redis://127.0.0.1:25581/1", "DATABASE_URL": url.render_as_string(hide_password=False),
        "DB_POOL_SIZE": "2", "DB_MAX_OVERFLOW": "1", "OMP_THREAD_LIMIT": "1",
    }
    python = REPO / ".venv/bin/python"
    db = await asyncpg.connect(url.set(drivername="postgresql").render_as_string(hide_password=False))
    try:
        assert await db.fetchval("select current_database()") == "career_" + PRODUCT
        await db.execute("create extension if not exists pg_trgm")
        async with process(REPO / BACKEND, env, python, "-m", "alembic", "upgrade", "head") as migration:
            assert await migration.wait() == 0
        mark("api")
        async with process(
            REPO / BACKEND, env, python, "-m", "uvicorn", ASGI, "--host", "127.0.0.1",
            "--port", "25585", "--no-access-log",
        ) as server:
            await ready(server, API + "/readyz", 200)
            yield db, url
    finally:
        await db.close()


@pytest.mark.anyio
async def test_signed_career(core):
    mark("migrations")
    async with product_api(core) as (db, url):
        mark("signup")
        async with account(core, "Practice Desk") as owner, account(core, "Separate Desk") as other:
            assert owner.org_id != other.org_id and owner.user_id != other.user_id
            mark("fixtures", passed="signup")
            records = await prepare(core, db, owner, other, url, API)
            async with web_site(
                PRODUCT, core.base_url, WEB, API, basic_env(), process, ready
            ):
                await inspect_pages(core, db, owner, other, records, WEB)
            if PRODUCT == "jaryan":
                await mixed_tracker(core, db, owner, records)
            if PRODUCT == "masir":
                await quiet_hours(core, db, owner, API)
            # The only completed conversations so far must be the two browser
            # playbooks. Every directly dispatched request must be cancelled.
            controlled = {"jaryan": 11, "masir": 6, "jooya": 6}[PRODUCT]
            totals = text("select status, count(*) from platform.agent_runs group by status")
            async with core.rt.sessionmaker() as session:
                assert dict((await session.execute(totals)).all()) == {"cancelled": controlled, "succeeded": 2}
            await clarify(core, db, owner)
            mark("unchanged")
            async with core.rt.sessionmaker() as session:
                for table in ("market_applications", "grants", "ai_calls"):
                    assert not await session.scalar(text(f"select count(*) from platform.{table}"))
                assert not await session.scalar(text("select count(*) from platform.approvals where status='pending'"))
                assert dict((await session.execute(totals)).all()) == {"cancelled": controlled, "succeeded": 4}
            assert not core.rt.ai.router.configured
            mark("cleanup", passed="unchanged")

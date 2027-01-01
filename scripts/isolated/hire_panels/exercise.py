"""Collected once per product under the existing Core integration harness."""

import asyncio
import base64
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.engine import make_url

from harness import ROOT, authorize, new_org, sign_up
from resana_core.registry import expand, load_file

import receipt
from panel_views import run_matrix

SLUG = os.environ["HIRE_PANEL"]
CODE = receipt.CODE[SLUG]
REPO = ROOT.parent / SLUG
MANIFEST = ROOT / "deploy/products" / f"{CODE}.yaml"
WEB = "http://127.0.0.1:25584"
API = "http://127.0.0.1:25585"
PREFIX = CODE.upper() + "_"
UI_CLIENT = "pazira" if SLUG == "pazir" else CODE + "-web"
API_CLIENT = "kadr" if SLUG == "kadr" else CODE + "-api"
AUTH = "/bff/auth" if SLUG == "ahanroba" else "/api/auth"
ENDPOINT = "/v1" + receipt.LIST[SLUG]
ENTITY = {"kadr": "jobs", "ahanroba": "pools", "pazir": "new_hires"}[SLUG]
LABEL = {"kadr": "title", "ahanroba": "name", "pazir": "name_fa"}[SLUG]


@pytest.fixture(scope="session")
def manifests(tmp_path_factory):
    directory = tmp_path_factory.mktemp("panel-registry")
    path = directory / MANIFEST.name
    origins = {PREFIX + "WEB_URL": WEB, PREFIX + "API_URL": API}
    if SLUG == "pazir":
        origins["PAZIRA_PORTAL_URL"] = "http://127.0.0.1:25586/welcome"
    path.write_text(expand(MANIFEST.read_text(), origins))
    spec = load_file(path)
    web = next(c for c in spec.oidc_clients if c.client_id == UI_CLIENT)
    api = next(c for c in spec.oidc_clients if c.client_id == API_CLIENT)
    assert web.redirect_uris == [WEB + AUTH + "/callback"]
    with pytest.MonkeyPatch.context() as patch:
        for key, value in origins.items():
            patch.setenv(key, value)
        patch.setenv(api.secret_variable(), secrets.token_urlsafe(36))
        yield directory


def runtime():
    return {key: os.environ[key] for key in (
        "PATH", "HOME", "LANG", "TZ", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
    )}


def service_settings(issuer, dsn):
    api = next(c for c in load_file(MANIFEST).oidc_clients if c.client_id == API_CLIENT)
    settings = {
        "ENV": "test", "ROOT_PATH": "", "DATABASE_URL": dsn,
        "DB_POOL_SIZE": "3", "DB_MAX_OVERFLOW": "1", "REDIS_URL": "redis://127.0.0.1:25581/1",
        "OIDC_ISSUER": issuer, "OIDC_JWKS_URL": issuer + "/.well-known/jwks.json",
        "PLATFORM_API_URL": issuer + "/platform/v1", "PLATFORM_TOKEN_URL": issuer + "/oauth/token",
        "PLATFORM_CLIENT_ID": API_CLIENT, "PLATFORM_CLIENT_SECRET": os.environ[api.secret_variable()],
    }
    web = {
        "NODE_ENV": "production", "ENVIRONMENT": "test", "NEXT_TELEMETRY_DISABLED": "1",
        "HOSTNAME": "127.0.0.1", "PORT": "25584", "OIDC_ISSUER": issuer,
        "OIDC_INTERNAL_URL": issuer, "OIDC_CLIENT_ID": UI_CLIENT, "PLATFORM_INTERNAL_URL": issuer,
        "API_INTERNAL_URL": API,
    }
    if SLUG == "kadr":
        settings.update(
            MIGRATION_DATABASE_URL=dsn, PUBLIC_BASE_URL=WEB, API_PUBLIC_URL=API,
            CAREERS_BASE_URL="http://127.0.0.1:25586",
            REGISTER_WITH_PLATFORM="false", BUS="memory", EMBEDDED_RELAY="false",
            ENCRYPTION_MASTER_KEY=secrets.token_hex(32),
        )
        web.update(WEB_PUBLIC_URL=WEB, KADR_API_INTERNAL_URL=API, COOKIE_SECURE="false")
    elif SLUG == "ahanroba":
        settings.update(
            PUBLIC_URL=WEB, RUN_OUTBOX_INLINE="false", DEV_SCHEDULER="false",
            ECOSYSTEM_TOKEN_URL=issuer + "/oauth/token", ECOSYSTEM_ISSUER=issuer,
            ECOSYSTEM_CLIENT_SECRET=settings["PLATFORM_CLIENT_SECRET"],
            ECOSYSTEM_LEGACY_REGISTRATION="false", OUTREACH_ENABLED="false",
            CONTACT_MASTER_KEY=base64.b64encode(secrets.token_bytes(32)).decode(),
            CONTACT_HASH_KEY=secrets.token_hex(32), SEARCH_URL="http://127.0.0.1:25587",
            KAFKA_BOOTSTRAP="127.0.0.1:25588",
        )
        web.update(PUBLIC_URL=WEB, COOKIE_SECURE="false")
    else:
        settings.update(
            PUBLIC_URL=WEB, WEB_URL=WEB, PORTAL_URL="http://127.0.0.1:25586/welcome",
            CALENDAR_INVITES="false", SECRET_KEY=secrets.token_hex(32),
        )
        web.update(
            APP_URL=WEB, SESSION_SECRET=secrets.token_hex(32),
            OIDC_SCOPES=(
                "openid profile pazira.new_hires:read pazira.new_hires:write pazira.templates:read "
                "pazira.templates:write pazira.contracts:read pazira.contracts:write pazira.documents:read "
                "pazira.documents:write pazira.tasks:read pazira.tasks:write pazira.checkins:read "
                "pazira.checkins:write pazira.probation:read pazira.probation:write pazira.settings:read "
                "pazira.settings:write pazira.reports:read core.ai:use core.agents:write core.approvals:write"
            ),
        )
    if SLUG != "kadr":
        # Neither list needs object storage. Keep the optional bucket preflight local.
        settings.update(
            S3_ENDPOINT="http://127.0.0.1:25589", S3_ACCESS_KEY=secrets.token_hex(12),
            S3_SECRET_KEY=secrets.token_hex(24),
        )
    env = {**runtime(), "AWS_EC2_METADATA_DISABLED": "true", "AWS_MAX_ATTEMPTS": "1"}
    return {**env, **{PREFIX + k: v for k, v in settings.items()}}, {**runtime(), **web}


@asynccontextmanager
async def process(directory, env, *args):
    child = await asyncio.create_subprocess_exec(
        *args, cwd=directory, env=env, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        yield child
    finally:
        if child.returncode is None:
            child.terminate()
            try:
                await asyncio.wait_for(child.wait(), 12)
            except TimeoutError:
                child.kill()
                await child.wait()
                raise


async def ready(child, url, expected):
    async with httpx.AsyncClient(trust_env=False, timeout=3, follow_redirects=False) as client:
        async with asyncio.timeout(55):
            while child.returncode is None:
                try:
                    if (await client.get(url)).status_code == expected:
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.25)
    raise RuntimeError("service stopped")


@asynccontextmanager
async def product(core):
    cfg = core.rt.settings
    assert ROOT.parent == Path("/work/src")
    assert core.base_url == f"http://127.0.0.1:{urlsplit(core.base_url).port}"
    assert cfg.env == "test" and cfg.public_url == cfg.issuer == core.base_url
    assert not cfg.kafka_bootstrap and not cfg.ai_catalog_refresh_hours
    assert not cfg.llm_providers and not core.rt.ai.router.configured
    assert (cfg.smtp_host, cfg.smtp_port) == ("127.0.0.1", 25582)
    assert core.mailpit.api == "http://127.0.0.1:25583"
    spec = (await core.rt.registry()).products[CODE]
    assert spec.api_url == API and spec.public_url == WEB
    url = make_url(cfg.database_url)
    assert (url.host, url.port, url.database) == ("127.0.0.1", 25580, "career_core")
    db = url.set(database="career_" + SLUG)
    env, web = service_settings(core.base_url, db.render_as_string(hide_password=False))
    backend = REPO / "apps/api"
    python = REPO / ".venv/bin/python"
    receipt.update(SLUG, "migrations")
    async with process(backend, env, python, "-m", "alembic", "upgrade", "head") as child:
        assert await asyncio.wait_for(child.wait(), 75) == 0
    receipt.update(SLUG, "api")
    target = ("ahanroba_api.main:create_app", "--factory") if SLUG == "ahanroba" else (
        CODE + "_api.main:app",
    )
    async with process(
        backend, env, python, "-m", "uvicorn", *target,
        "--host", "127.0.0.1", "--port", "25585", "--no-access-log",
    ) as api:
        await ready(api, API + "/readyz", 200)
        standalone = REPO / "apps/web/.next/standalone/apps/web"
        # These previews bind localhost with IPv4 first. A numeric listener
        # makes the default-locale rewrite look external to standalone Next.
        preview = SLUG in {"kadr", "ahanroba"}
        launcher = REPO / "scripts/preview-web.mjs" if preview else standalone / "server.js"
        receipt.update(SLUG, "web", launcher=launcher.name)
        async with process(standalone, web, "node", launcher) as server:
            await ready(server, WEB + AUTH + "/login", 307)
            yield


def examples():
    if SLUG == "kadr":
        return [{"title": title, "city": "Karaj"} for title in ("Studio Designer", "Sales Analyst")]
    if SLUG == "ahanroba":
        return [{"name": name, "visibility": "private"} for name in ("Studio design", "Retail hiring")]
    today = datetime.now(UTC).date()
    return [
        {"name_fa": name, "position_title": role, "mobile": f"0912000000{n}",
         "start_date": (today + timedelta(days=14 + n)).isoformat(), "language": "en"}
        for n, (name, role) in enumerate((("Elias Chen", "Studio Designer"), ("Dana Park", "Analyst")))
    ]


async def seed(client):
    rows = {}
    for sample in examples():
        result = await client.post(ENDPOINT, json=sample, headers={"Idempotency-Key": str(uuid4())})
        receipt.update(SLUG, "create", create_status=result.status_code)
        assert result.status_code == 201
        item = result.json()
        assert item[LABEL] == sample[LABEL] and item["id"] not in rows
        rows[item["id"]] = sample[LABEL]
    assert len(rows) == 2
    return rows


async def snapshot(client, rows):
    params = {"status": "all"} if SLUG == "kadr" else {}
    response = await client.get(ENDPOINT, params=params)
    assert response.status_code == 200
    listing = response.json()
    if SLUG != "ahanroba":
        assert listing["total"] == 2
        listing = listing["items"]
    assert len(listing) == 2 and {item["id"]: item[LABEL] for item in listing} == rows
    details = {}
    for key, label in rows.items():
        response = await client.get(f"{ENDPOINT}/{key}")
        assert response.status_code == 200 and response.headers["etag"]
        item = response.json()
        assert item["id"] == key and item[LABEL] == label
        if SLUG == "ahanroba":
            assert item["visibility"] == "private" and item["member_count"] == 0
        elif SLUG == "kadr":
            assert item["status"] == "draft" and item["published_at"] is None
        else:
            assert item["status"] == "draft" and item["invited_at"] is None
            assert item["source"] == "manual" and not item["needs_review"]
        details[key] = (response.headers["etag"], item)
    return listing, details


@pytest.mark.anyio
async def test_hire_panels(core):
    async with product(core):
        receipt.update(SLUG, "signup")
        owner = await sign_up(
            core, "Rana Reed", client_id=UI_CLIENT,
            scope="openid profile email core.me:read core.orgs:write",
        )
        try:
            receipt.update(SLUG, "organization")
            await new_org(core, owner, "Juniper Market", install=False)
            scope = f"openid profile email {CODE}.{ENTITY}:read {CODE}.{ENTITY}:write"
            owner.token = await authorize(core, owner.browser, UI_CLIENT, scope)
            async with httpx.AsyncClient(
                base_url=API, headers=owner.auth(), trust_env=False, timeout=15,
            ) as client:
                receipt.update(SLUG, "create")
                rows = await seed(client)
                receipt.update(SLUG, "snapshot", records=len(rows))
                before = await snapshot(client, rows)

                async def unchanged():
                    assert await snapshot(client, rows) == before

                receipt.update(SLUG, "browser")
                passed = await run_matrix(SLUG, core, owner, WEB, AUTH, rows, unchanged)
                receipt.update(SLUG, "persistence")
                await unchanged()
                assert not core.rt.ai.router.configured
                receipt.update(SLUG, "teardown" if passed else "views", unchanged=True)
                assert passed
        finally:
            await owner.browser.aclose()

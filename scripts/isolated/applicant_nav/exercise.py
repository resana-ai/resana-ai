"""Collected once per product under the existing Core integration harness."""

import asyncio
import json
from contextlib import asynccontextmanager
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from harness import ROOT, _csrf, authorize, new_org, sign_up
from resana_core.registry import expand, load_file

import receipt
from applicant_views import run_matrix

SLUG = os.environ["APPLICANT_PRODUCT"]
CODE = receipt.CODE[SLUG]
REPO = ROOT.parent / SLUG
MANIFEST = ROOT / "deploy/products" / f"{CODE}.yaml"
WEB = "http://127.0.0.1:25584"
API = "http://127.0.0.1:25585"
PREFIX = CODE.upper() + "_"
UI_CLIENT = "pazira" if SLUG == "pazir" else CODE + "-web"
API_CLIENT = "kadr" if SLUG == "kadr" else CODE + "-api"
ADMIN = "http://127.0.0.1:25586"
PORTAL = WEB + "/welcome"


@pytest.fixture(scope="session")
def manifests(tmp_path_factory):
    directory = tmp_path_factory.mktemp("applicant-registry")
    path = directory / MANIFEST.name
    origins = {PREFIX + "WEB_URL": ADMIN, PREFIX + "API_URL": API}
    if SLUG == "pazir":
        origins["PAZIRA_PORTAL_URL"] = PORTAL
    path.write_text(expand(MANIFEST.read_text(), origins))
    spec = load_file(path)
    web = next(c for c in spec.oidc_clients if c.client_id == UI_CLIENT)
    api = next(c for c in spec.oidc_clients if c.client_id == API_CLIENT)
    assert web.redirect_uris == [ADMIN + "/api/auth/callback"]
    if SLUG == "pazir":
        portal = next(c for c in spec.oidc_clients if c.client_id == "pazira-portal")
        assert portal.redirect_uris == [PORTAL + "/api/auth/callback"]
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
        "PORT": "25584",
    }
    if SLUG == "kadr":
        settings.update(
            MIGRATION_DATABASE_URL=dsn, PUBLIC_BASE_URL=ADMIN, API_PUBLIC_URL=API,
            CAREERS_BASE_URL=WEB, REGISTER_WITH_PLATFORM="false", BUS="memory",
            EMBEDDED_RELAY="false", ENCRYPTION_MASTER_KEY=secrets.token_hex(32),
        )
        web.update(
            HOSTNAME="localhost", KADR_API_INTERNAL_URL=API, CAREERS_PUBLIC_URL=WEB,
            CAREERS_PRIMARY_HOSTS=urlsplit(WEB).netloc + ",localhost:25584",
        )
    else:
        settings.update(
            PUBLIC_URL=ADMIN, WEB_URL=ADMIN, PORTAL_URL=PORTAL, CALENDAR_INVITES="false",
            SECRET_KEY=secrets.token_hex(32), S3_ENDPOINT="http://127.0.0.1:25589",
            S3_ACCESS_KEY=secrets.token_hex(12), S3_SECRET_KEY=secrets.token_hex(24),
        )
        web.update(
            HOSTNAME="127.0.0.1", APP_URL=PORTAL, API_INTERNAL_URL=API, OIDC_ISSUER=issuer,
            OIDC_INTERNAL_URL=issuer, OIDC_CLIENT_ID="pazira-portal",
            OIDC_SCOPES="openid profile pazira.portal:read", SESSION_SECRET=secrets.token_hex(32),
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
    assert spec.api_url == API and spec.public_url == ADMIN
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
    async with process(
        backend, env, python, "-m", "uvicorn", CODE + "_api.main:app",
        "--host", "127.0.0.1", "--port", "25585", "--no-access-log",
    ) as api:
        await ready(api, API + "/readyz", 200)
        name = receipt.APP[SLUG]
        standalone = REPO / "apps" / name / ".next/standalone/apps" / name
        receipt.update(SLUG, "web", application=name)
        async with process(
            standalone, web, "node", "--dns-result-order=ipv4first", "server.js",
        ) as server:
            await ready(server, (PORTAL if SLUG == "pazir" else WEB) + "/api/healthz", 200)
            yield db, env


async def employee(core, lang, name):
    # Keep a fresh password in memory for the portal's explicit prompt=login.
    email = secrets.token_hex(10) + "@resana.test"
    password = secrets.token_urlsafe(18) + "Aa1!"
    async with httpx.AsyncClient(base_url=core.base_url, trust_env=False) as browser:
        page = await browser.get("/signup")
        form = {"name": name, "email": email, "password": password, "accept": "yes",
                "csrf": _csrf(page.text)}
        sent = await browser.post("/signup", data=form)
        assert sent.status_code == 200
        await core.deliver_mail()
        verified = await browser.post("/signin/code/verify", data={
            "email": email, "code": await core.mailpit.code_for(email),
            "csrf": _csrf(sent.text), "purpose": "verify",
        })
        assert verified.status_code in (302, 303)
        token = await authorize(
            core, browser, "pazira-portal", "openid profile email core.me:read pazira.portal:read",
        )
        me = await browser.get("/platform/v1/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        user_id = me.json().get("sub") or me.json()["id"]
    fa = lang == "fa"
    return {
        "name": name, "lang": lang, "user_id": user_id,
        "agenda": ("معارفه با " if fa else "Orientation with ") + name,
        "place": "استودیو" if fa else "Studio",
        "why": "برای کارت ورود" if fa else "For your building pass",
        "text": "جلسه در استودیو است." if fa else "The meeting is at the studio.",
    }, (email, password, token)


async def prepare(core, env):
    owner = await sign_up(
        core, "Rana Reed", client_id=UI_CLIENT,
        scope="openid profile email core.me:read core.orgs:write",
    )
    try:
        org = await new_org(core, owner, "Juniper Market", install=False)
    finally:
        await owner.browser.aclose()
    people, sessions = [], []
    if SLUG == "pazir":
        names = ("Mira Rae", "سارا میری", "لیلا رضایی", "Mina Kay")
        for (lang, _), name in zip(receipt.VIEWS, names, strict=True):
            person, session = await employee(core, lang, name)
            people.append(person)
            sessions.append(session)
        assert len({p["user_id"] for p in people}) == len(receipt.VIEWS)
    receipt.update(SLUG, "seed")
    data = {"org": org, "owner": owner.user_id, "people": people}
    proc = await asyncio.create_subprocess_exec(
        REPO / ".venv/bin/python", "/work/job/applicant_nav/seed.py", cwd="/work",
        env={**env, "APPLICANT_PRODUCT": SLUG}, stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(proc.communicate(json.dumps(data).encode()), 45)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode:
        import re
        receipt.update(SLUG, "seed", seed_lines=[
            int(line) for line in re.findall(rb'[/]seed[.]py", line (\d+)', stderr)[-4:]
        ])
        raise AssertionError("fixture")
    receipt.update(SLUG, "verify-fixture", records=len(people) if people else 2)
    async with httpx.AsyncClient(base_url=API, trust_env=False, timeout=15) as client:
        if SLUG == "kadr":
            listing = await client.get("/v1/public/sites/juniper/jobs")
            assert listing.status_code == 200
            items = {row["slug"]: row for row in listing.json()["items"]}
            assert set(items) == {"designer", "analyst"} and all(j["accepting"] for j in items.values())
            return org, [items] * len(receipt.VIEWS)
        for person, (email, password, token) in zip(people, sessions, strict=True):
            reply = await client.get("/v1/portal/me", headers={"Authorization": f"Bearer {token}"})
            assert reply.status_code == 200
            me = reply.json()
            assert not me["consent_required"] and me["name_fa"] == person["name"]
            assert me["next_step"] == "contract" and me["status"] == "preboarding"
            person.update(login=(email, password), progress=me["progress"], start=me["start_date"])
        return org, people


async def snapshot(engine, tenant):
    tables = {
        "kadr": {
            "kadr_api.jobs": 2, "kadr_api.job_postings": 2,
            "kadr_api.candidates": 0, "kadr_api.applications": 0,
        },
        "pazir": {
            "new_hires": 4, "documents": 4, "agenda_items": 4, "tasks": 4, "contracts": 4,
            "signature_challenges": 0, "signature_records": 0, "contract_change_requests": 0,
            "uploads": 0,
        },
    }[SLUG]
    rows = {}
    async with engine.begin() as connection:
        await connection.execute(text("SET TRANSACTION READ ONLY"))
        await connection.execute(text("SELECT set_config('app.tenant_id', :tenant, true)"),
                                 {"tenant": tenant})
        for table, expected in tables.items():
            query = text(f"SELECT row_to_json(t)::text FROM {table} AS t ORDER BY t.id")
            rows[table] = list(await connection.scalars(query))
            assert len(rows[table]) == expected
    return rows


@pytest.mark.anyio
async def test_applicant_nav(core):
    async with product(core) as (db, env):
        receipt.update(SLUG, "signup")
        tenant, cases = await prepare(core, env)
        engine = create_async_engine(db)
        try:
            receipt.update(SLUG, "snapshot")
            before = await snapshot(engine, tenant)

            async def unchanged():
                assert await snapshot(engine, tenant) == before

            receipt.update(SLUG, "browser")
            passed = await run_matrix(SLUG, core.base_url, WEB, cases, unchanged)
            receipt.update(SLUG, "persistence")
            await unchanged()
            assert not core.rt.ai.router.configured
            receipt.update(SLUG, "teardown" if passed else "views", unchanged=True)
            assert passed
        finally:
            await engine.dispose()

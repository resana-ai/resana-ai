"""Collect under Core's integration tests to use its live app, SMTP and model counter."""

import asyncio
from contextlib import asynccontextmanager
import os
import secrets
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import httpx
import pytest
from sqlalchemy.engine import make_url

from harness import ROOT, _csrf, authorize
from resana_core.registry import expand, load_file
import receipt
from panel_views import inspect_workspace

PRODUCT = os.environ["SHARED_PANEL_PRODUCT"]
assert PRODUCT in receipt.PRODUCTS
REPO = ROOT.parent / PRODUCT
CLIENT = PRODUCT + "-web"
SERVICE = "shafaf" if PRODUCT == "shafaf" else PRODUCT + "-api"
WEB = "http://127.0.0.1:25584"
API = "http://127.0.0.1:25585"
SOURCE = ROOT / "deploy/products" / f"{PRODUCT}.yaml"
PREFIX = PRODUCT.upper() + "_"
SERVICE_KEY = secrets.token_urlsafe(36)


@pytest.fixture(scope="session")
def manifests(tmp_path_factory):
    urls = {PREFIX + "WEB_URL": WEB, PREFIX + "API_URL": API}
    if PRODUCT == "tavan":
        urls["TAVAN_PLAYER_URL"] = "http://127.0.0.1:25586"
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
        settings.update(ROOM_URL="http://127.0.0.1:25586")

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
        await db.execute(f"CREATE ROLE panel_app LOGIN PASSWORD '{password}' NOSUPERUSER NOBYPASSRLS")
        schemas = {
            "tavan": ("tavan_api", "tavan_grader"), "shafaf": ("shafaf_api",), "sohbat": ("public",),
        }
        for schema in schemas[PRODUCT]:
            await db.execute(f"GRANT USAGE ON SCHEMA {schema} TO panel_app")
            await db.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {schema} TO panel_app")
            await db.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {schema} TO panel_app")
        settings["DATABASE_URL"] = database_url(owner.set(username="panel_app", password=password))
        if PRODUCT == "shafaf":
            mark("directory")
            # Two local directory entries only. Experiences are created by the owner through the API.
            for slug, en, fa in COMPANIES:
                await db.execute("""
                    INSERT INTO shafaf_api.companies
                        (id,tenant_id,slug,name_fa,name_en,aliases,extra_domains,cities,
                         claim_status,status,industry,rating_cache,search_text,version,created_at,updated_at)
                    VALUES ($1,'public',$2,$3,$4,'{}','{}','{}','unclaimed','active','software',
                            '{}'::jsonb,$5,1,now(),now())
                """, "cmp_" + secrets.token_hex(12), slug, fa, en, en.lower() + " " + fa)

        mark("api")
        async with server(REPO, {PREFIX + k: v for k, v in settings.items()}, API + "/readyz",
                          python, "-m", "uvicorn", PRODUCT + "_api.main:create_app", "--factory",
                          "--host", "127.0.0.1", "--port", "25585", "--no-access-log"):
            web_env = {
                "APP_URL": WEB, "API_INTERNAL_URL": API, "PORT": "25584", "HOSTNAME": "127.0.0.1",
                "SESSION_SECRET": secrets.token_hex(32), "NEXT_TELEMETRY_DISABLED": "1",
                "OIDC_ISSUER": core.base_url, "OIDC_PUBLIC_ISSUER": core.base_url,
                "RESANA_CORE_URL": core.base_url, "RESANA_COPILOT_URL": core.base_url + "/copilot",
                "PUBLIC_API_URL": API, "PLAYER_URL": "http://127.0.0.1:25586",
                "ROOM_URL": "http://127.0.0.1:25586", "ENVIRONMENT": "test", "NODE_ENV": "production",
            }
            mark("web")
            async with server(REPO / "apps/web/.next/standalone/apps/web", web_env, WEB + "/api/healthz",
                              "node", "server.js"):
                yield db
    finally:
        await db.close()


async def workspace(core, email, password):
    """Use Core's forms to provision a local owner. Each browser signs in independently."""
    async with httpx.AsyncClient(base_url=core.base_url, trust_env=False, timeout=30) as http:
        async def form(path, **fields):
            page = await http.get(path)
            assert page.status_code == 200
            return await http.post(path, data={"csrf": _csrf(page.text), **fields})

        mark("signup")
        sent = await form("/signup", name="Studio Planner", email=email, password=password, accept="yes")
        assert sent.status_code == 200
        await core.deliver_mail()
        checked = await http.post("/signin/code/verify", data={
            "email": email, "code": await core.mailpit.code_for(email), "purpose": "verify",
            "csrf": _csrf(sent.text),
        })
        assert checked.status_code in (302, 303)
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
            "tavan": "tavan.assessments:write tavan.assessments:read",
            "sohbat": "sohbat.kits:write sohbat.kits:read",
            "shafaf": "shafaf.contributions:read shafaf.reviews:write",
        }[PRODUCT]
        token = await authorize(core, http, CLIENT, "openid profile email " + scope)
        return {"Authorization": "Bearer " + token, "X-Resana-Org": org}


COMPANIES = (
    ("north-orchard", "North Orchard", "باغ شمال"),
    ("sunset-studio", "Sunset Studio", "کارگاه غروب"),
)
TABLES = {
    "tavan": ("tavan_api.assessments", "tavan_api.invitations", "tavan_api.public_links"),
    "sohbat": ("kits", "questions", "competencies", "kit_versions", "interviews", "invitations"),
    "shafaf": ("shafaf_api.interview_experiences", "shafaf_api.companies", "shafaf_api.moderation_cases"),
}


async def seed(api):
    async def create(path, **body):
        response = await api.post("/v1/" + path, headers={"Idempotency-Key": str(uuid4())}, json=body)
        if response.status_code not in (200, 201):
            receipt.update(PRODUCT, "fixture", api_status=response.status_code)
            raise AssertionError("record creation")
        return response.json()

    data = []
    if PRODUCT == "tavan":
        for title, slug in (("Warehouse planning", "excel-basic"), ("تحلیل فروش", "sql-basic")):
            test = await api.get("/v1/tests/" + slug)
            assert test.status_code == 200
            result = await create("assessments", title=title, test_ids=[test.json()["id"]])
            assert result["status"] == "draft" and result["title"] == title
            assert result["components"]
            data.append({"id": result["id"], "title": title, "deadline": result["settings"]["deadline_days"]})
    elif PRODUCT == "sohbat":
        for title, language, template in (
            ("Customer support associate", "en", "customer_support"),
            ("طراح محصول", "fa", "product_manager"),
        ):
            result = await create("kits", title=title, language=language, template_id=template, duration_min=20)
            assert result["status"] == "draft" and result["title"] == title
            data.append({"id": result["id"], "title": title})
    else:
        for (slug, _, _), (story, question) in zip(COMPANIES, (
            ("A coordinator explained the timeline and we walked through a planning exercise.",
             "How would you estimate the number of shifts needed next week?"),
            ("ابتدا درباره روند مصاحبه توضیح دادند و سپس یک نمونه از برنامه‌ریزی کار را بررسی کردیم.",
             "برای پیگیری وضعیت هر سفارش چه اطلاعاتی لازم است؟"),
        ), strict=True):
            result = await create("companies/" + slug + "/interviews", stages=["phone_screen", "technical"],
                                  duration_band="1-2w", difficulty=3, experience_rating=4, outcome="no_offer",
                                  questions=[question], description=story,
                                  consent={"terms": True, "anonymous_publication": True})
            assert result["status"] == "pending_moderation"
            data.append({"id": result["id"], "story": story, "question": question})
        owned = await api.get("/v1/me/contributions")
        assert owned.status_code == 200
        entries = owned.json()["interviews"]
        assert len(entries) == 2 and all(item["can_edit"] and item["version"] for item in entries)
        assert {item["id"] for item in entries} == {item["id"] for item in data}
    assert len({item["id"] for item in data}) == 2
    return data


@pytest.mark.anyio
async def test_shared_panels(core):
    async with application(core) as db:
        email = "editor-" + secrets.token_hex(8) + "@resana.test"
        password = secrets.token_urlsafe(24) + "Aa1!"
        headers = await workspace(core, email, password)
        mark("fixture")
        async with httpx.AsyncClient(base_url=API, headers=headers, trust_env=False, timeout=25) as api:
            records = await seed(api)

        async def snapshot():
            return [await db.fetch("SELECT * FROM " + table + " ORDER BY id") for table in TABLES[PRODUCT]]

        before = await snapshot()
        # Sohbat also owns published practice kits. Include them in the full comparison,
        # but check the draft count and state specifically for this new organization.
        owned = before[0] if PRODUCT == "shafaf" else [
            row for row in before[0] if row["tenant_id"] == headers["X-Resana-Org"]
        ]
        assert {row["id"] for row in owned} == {entry["id"] for entry in records}
        status = "pending_moderation" if PRODUCT == "shafaf" else "draft"
        assert all(row["status"] == status for row in owned)
        if PRODUCT != "shafaf":
            assert not before[-1] and not before[-2]

        async def unchanged():
            assert await snapshot() == before

        receipt.update(PRODUCT, "browser", records=len(records))
        await inspect_workspace(PRODUCT, REPO, core.base_url, WEB, email, password, records, unchanged)
        await unchanged()
        mark("unchanged")
        receipt.require_views(PRODUCT)

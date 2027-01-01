"""Collected by Core's integration suite with its local signup and mail fixtures."""

import ast
import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
import re
import secrets
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from harness import ROOT, authorize, new_org, sign_up
from resana_core.registry import expand, load_file

from hire_views import run_matrix
import receipt

REPO = ROOT.parent / "niroo"
WEB = "http://127.0.0.1:25584"
API = "http://127.0.0.1:25585"
ADDRESSES = {"NIROO_PUBLIC_URL": WEB, "NIROO_API_URL": API, "NIROO_CHAT_URL": "http://127.0.0.1:25586"}
SOURCE = ROOT / "deploy/products/niroo.yaml"
REQUEST = "I need a cashier for my shop in Karaj"
LIGHTHOUSE = Path("/work/job/hire-nav/lighthouse").is_file()


@pytest.fixture(scope="session")
def manifests(tmp_path_factory):
    directory = tmp_path_factory.mktemp("hire-registry")
    manifest = directory / SOURCE.name
    manifest.write_text(expand(SOURCE.read_text(), ADDRESSES))
    spec = load_file(manifest)
    web = next(c for c in spec.oidc_clients if c.client_id == "niroo-web")
    api = next(c for c in spec.oidc_clients if c.client_id == "niroo-api")
    assert web.redirect_uris == [WEB + "/auth/callback"]
    with pytest.MonkeyPatch.context() as patch:
        for key, value in ADDRESSES.items():
            patch.setenv(key, value)
        patch.setenv(api.secret_variable(), secrets.token_urlsafe(36))
        yield directory


def runtime_env():
    return {key: os.environ[key] for key in (
        "PATH", "HOME", "LANG", "TZ", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
    )}


@asynccontextmanager
async def process(directory, env, *args):
    child = await asyncio.create_subprocess_exec(
        *args, cwd=directory, env=env, stdout=asyncio.subprocess.DEVNULL,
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


async def ready(child, url, expected):
    async with httpx.AsyncClient(trust_env=False, timeout=3, follow_redirects=False) as client:
        async with asyncio.timeout(50):
            while child.returncode is None:
                try:
                    if (await client.get(url)).status_code == expected:
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.25)
    raise RuntimeError("service exited before startup")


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
    spec = (await core.rt.registry()).products["niroo"]
    assert spec.api_url == API and spec.public_url == WEB
    api = next(c for c in load_file(SOURCE).oidc_clients if c.client_id == "niroo-api")
    url = make_url(cfg.database_url)
    assert (url.host, url.port, url.database) == ("127.0.0.1", 25580, "career_core")
    db = url.set(database="career_niroo")
    issuer = core.base_url
    env = {
        **runtime_env(), "NIROO_API_ENV": "test", "NIROO_API_PLATFORM": "resana",
        "NIROO_API_DATABASE_URL": db.render_as_string(hide_password=False),
        "NIROO_API_REDIS_URL": "redis://127.0.0.1:25581/1",
        "NIROO_API_DB_POOL_SIZE": "3", "NIROO_API_DB_MAX_OVERFLOW": "1",
        "NIROO_API_PUBLIC_URL": WEB, "NIROO_API_WEB_URL": WEB,
        "NIROO_API_API_PUBLIC_URL": API, "NIROO_API_CORE_REGISTER": "false",
        "NIROO_API_CORE_ISSUER": issuer, "NIROO_API_OIDC_ISSUER": issuer,
        "NIROO_API_CORE_JWKS_URL": issuer + "/.well-known/jwks.json",
        "NIROO_API_OIDC_JWKS_URL": issuer + "/.well-known/jwks.json",
        "NIROO_API_PLATFORM_API_URL": issuer + "/platform/v1",
        "NIROO_API_PLATFORM_TOKEN_URL": issuer + "/oauth/token",
        "NIROO_API_OAUTH_ENDPOINT": issuer + "/oauth/token",
        "NIROO_API_CLIENT_SECRET": os.environ[api.secret_variable()],
        "NIROO_API_AI_MODE": "rules", "NIROO_API_RUN_RELAY": "false",
        "NIROO_API_RUN_CONSUMERS": "false", "NIROO_API_KAFKA_BOOTSTRAP": "",
    }
    backend = REPO / "apps/api"
    python = REPO / ".venv/bin/python"
    receipt.update(phase="migrations")
    async with process(backend, env, python, "-m", "alembic", "upgrade", "head") as child:
        assert await asyncio.wait_for(child.wait(), 60) == 0
    receipt.update(phase="api")
    async with process(
        backend, env, python, "-m", "uvicorn", "niroo_api.app:app", "--host", "127.0.0.1",
        "--port", "25585", "--no-access-log",
    ) as api_child:
        await ready(api_child, API + "/readyz", 200)
        receipt.update(phase="web")
        standalone = REPO / "apps/web/.next/standalone/apps/web"
        web_env = {
            **runtime_env(), "NODE_ENV": "production", "ENVIRONMENT": "test",
            "HOSTNAME": "127.0.0.1", "PORT": "25584", "NEXT_TELEMETRY_DISABLED": "1",
            "NIROO_WEB_PUBLIC_URL": WEB, "NIROO_WEB_API_INTERNAL_URL": API,
            "NIROO_WEB_API_PUBLIC_URL": API, "NIROO_WEB_IDENTITY_INTERNAL_URL": issuer,
            "NIROO_WEB_IDENTITY_PUBLIC_URL": issuer, "NIROO_WEB_SESSION_SECRET": secrets.token_hex(32),
        }
        async with process(standalone, web_env, "node", "server.js") as web_child:
            await ready(web_child, WEB + "/hires", 307)
            yield


async def create(client, path, **body):
    response = await client.post(path, json=body, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code == 201
    return response.json()


async def snapshot(client, path):
    project = await client.get(path)
    listing = await client.get("/v1/hires", params={"state": "all"})
    assert project.status_code == listing.status_code == 200
    detail, page = project.json(), listing.json()
    assert page["total"] == 1 and [item["id"] for item in page["items"]] == [detail["id"]]
    assert detail["state"] == "intake" and detail["published_at"] is None
    assert detail["role_title"] == "Cashier" and detail["intake"]["pending_action_id"] is None
    assert project.headers["ETag"]
    return project.headers["ETag"], detail, page


async def preverified_business(core, owner, org, business):
    """One fixture precondition before intake. No account or submitted record is edited."""
    url = make_url(core.rt.settings.database_url)
    assert core.rt.settings.env == "test" and owner.email.endswith("@resana.test")
    assert (url.host, url.port, url.database) == ("127.0.0.1", 25580, "career_core")
    assert business["resana_org_id"] == org and business["verified_phone"] is False
    db = create_async_engine(url.set(database="career_niroo"))
    try:
        async with db.begin() as conn:
            tenant = business["id"]
            await conn.execute(text("SELECT set_config('app.tenant_id', :tenant, true)"),
                               {"tenant": tenant})
            result = await conn.execute(text("""
                UPDATE niroo_api.businesses SET verified_phone = TRUE
                WHERE current_database() = 'career_niroo'
                  AND id = :tenant AND tenant_id = :tenant AND resana_org_id = :org
                  AND owner_user_id = :owner AND NOT verified_phone
                  AND NOT EXISTS (
                    SELECT 1 FROM niroo_api.hire_projects WHERE business_id = :tenant
                  )
                RETURNING id
            """), {"tenant": tenant, "org": org, "owner": owner.user_id})
            assert result.scalar_one() == tenant
    finally:
        await db.dispose()
    receipt.update(phone_precondition="separate-synthetic-business-before-intake",
                   phone_provider_tested=False)


def intake_example():
    # Share the product's public synthetic fixture without importing test doubles.
    fixture = ast.parse((REPO / "apps/api/tests/conftest.py").read_text())
    values = {
        node.targets[0].id: ast.literal_eval(node.value)
        for node in fixture.body if isinstance(node, ast.Assign)
        and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in ("STORY", "INTAKE_ANSWERS")
    }
    return values["STORY"], values["INTAKE_ANSWERS"]


async def publish(client, business):
    receipt.update(phase="vacancy-intake")
    story, answers = intake_example()
    result = await create(client, "/v1/hires", text=story)
    hire = result["hire_id"]
    path = "/v1/hires/" + hire
    turns = 0
    while question := result["next_question"]:
        assert turns < 8
        response = await client.post(
            path + "/intake", json={"answer": answers[question["id"]]},
            headers={"Idempotency-Key": str(uuid4())},
        )
        assert response.status_code == 200
        result = response.json()
        assert result["hire_id"] == hire
        turns += 1
    approval = result["pending_action_id"]
    assert turns and approval and result["state"] == "awaiting_publish_approval"
    receipt.update(phase="vacancy-review", intake_answers=turns)
    decision = "/v1/approvals/" + approval
    response = await client.get(decision)
    assert response.status_code == 200
    card = response.json()
    assert card["id"] == approval and card["hire_id"] == hire
    assert card["action"] == "publish" and card["status"] == "pending" and card["can_decide"]
    receipt.update(phase="vacancy-decision", linked_approval=bool(card["approval_request_id"]))
    response = await client.post(
        decision + "/decision", json={"decision": "approve"},
        headers={"Idempotency-Key": str(uuid4())},
    )
    receipt.update(decision_http=response.status_code)
    assert response.status_code == 200
    outcome = response.json()
    assert outcome["id"] == approval and outcome["status"] == "executed" and outcome["executed"]
    receipt.update(phase="vacancy-readback")
    response = await client.get(path)
    assert response.status_code == 200
    project = response.json()
    assert project["id"] == hire and project["state"] == "collecting" and project["collecting"]
    assert project["published_at"]
    links = await client.get(path + "/links")
    assert links.status_code == 200
    code = next(item["code"] for item in links.json() if item["kind"] == "web")
    assert re.fullmatch(r"[A-Za-z0-9_-]{3,40}", code)
    receipt.update(phase="vacancy-public")
    async with httpx.AsyncClient(trust_env=False, timeout=15) as public:
        response = await public.get(f"{API}/v1/public/jobs/{code}")
        assert response.status_code == 200
        job = response.json()
        assert job["open"] is True and job["code"] == code and job["published_at"]
        assert job["facts"]["business_name"] == business["name"]
        assert job["facts"]["role_title"] == project["role_title"]
        assert job["title"] and job["body"]
        page = await public.get(f"{WEB}/j/{code}")
        assert page.status_code == 200 and business["name"] in page.text and "<h1" in page.text
    receipt.update(vacancy_open=True)
    return code


async def vacancy(core, first_owner, first_org, first_business):
    receipt.update(phase="vacancy-signup")
    owner = await sign_up(
        core, "Jamie Lake", client_id="niroo-web",
        scope="openid profile email core.me:read core.orgs:write",
    )
    try:
        assert owner.user_id != first_owner
        org = await new_org(core, owner, "Maple Roastery", install=False)
        assert org != first_org
        receipt.update(phase="vacancy-consent")
        owner.token = await authorize(
            core, owner.browser, "niroo-web",
            "openid profile email niroo.hires:read niroo.hires:write niroo.settings:write "
            "niroo.approvals:write core.approvals:write",
        )
        async with httpx.AsyncClient(
            base_url=API, headers=owner.auth(), trust_env=False, timeout=30,
        ) as client:
            receipt.update(phase="vacancy-business")
            business = await create(client, "/v1/business", name="Maple Roastery", city="Shiraz",
                                    industry="cafe_restaurant", area="Zand Street")
            assert business["id"] != first_business
            receipt.update(phase="vacancy-prerequisite")
            await preverified_business(core, owner, org, business)
            client.headers["X-Resana-Org"] = business["id"]
            checked = await client.get("/v1/business")
            assert checked.status_code == 200 and checked.json()["verified_phone"] is True
            return await publish(client, business)
    finally:
        await owner.browser.aclose()


@pytest.mark.anyio
async def test_signed_niroo_navigation(core):
    async with product(core):
        receipt.update(phase="signup")
        owner = await sign_up(
            core, "Rana Reed", client_id="niroo-web",
            scope="openid profile email core.me:read core.orgs:write",
        )
        try:
            receipt.update(phase="organization")
            org = await new_org(core, owner, "Juniper Market", install=False)
            owner.token = await authorize(
                core, owner.browser, "niroo-web",
                "openid profile email niroo.hires:read niroo.hires:write niroo.settings:write",
            )
            async with httpx.AsyncClient(
                base_url=API, headers=owner.auth(), trust_env=False, timeout=15,
            ) as client:
                receipt.update(phase="business")
                business = await create(client, "/v1/business", name="Juniper Market", city="Karaj")
                assert business["resana_org_id"] == org
                client.headers["X-Resana-Org"] = business["id"]
                receipt.update(phase="draft")
                draft = await create(client, "/v1/hires", text=REQUEST)
                path = "/v1/hires/" + draft["hire_id"]
                receipt.update(phase="snapshot")
                before = await snapshot(client, path)

                async def unchanged():
                    assert await snapshot(client, path) == before

                receipt.update(phase="browser")
                passed = await run_matrix(core, owner, WEB, draft["hire_id"], REQUEST, unchanged)
                receipt.update(phase="persistence")
                await unchanged()
                assert not core.rt.ai.router.configured
                receipt.update(draft_unchanged=True, phase="views" if not passed else "teardown")
                assert passed
                if LIGHTHOUSE:
                    from web_budget import measure
                    code = await vacancy(core, owner.user_id, org, business["id"])
                    await unchanged()
                    await measure(WEB, code, runtime_env())
                    assert not core.rt.ai.router.configured
                    receipt.update(phase="isolation")
                    await unchanged()
                    receipt.update(original_draft_preserved=True, phase="teardown")
        finally:
            await owner.browser.aclose()

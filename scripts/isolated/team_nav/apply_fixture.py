"""An isolated Fori local integration test. Only the SMS challenge lives in memory."""

import asyncio
from contextlib import asynccontextmanager
from datetime import date
import json
import os
from pathlib import Path
import secrets
import socket
from types import SimpleNamespace

import pytest
from httpx import AsyncClient, ConnectError, HTTPError, TimeoutException
from sqlalchemy import select
import uvicorn

from fori_api import clock
from fori_api.domain.rules import normalize_rules, rules_to_json
from fori_api.ids import new_id
from fori_api.models import Branch
from fori_api.models.candidates import Applicant, Application, ApplySession, EligibilityResult
from fori_api.models.hiring import Opening, Requisition, RuleSet
from fori_api.models.platform import OutboxEvent
from fori_api.models.scheduling import ScheduledMessage
from fori_api.models.work import FunnelEvent
import receipt

APPLY = Path("/work/src/fori/apps/apply")
assert Path.cwd() == APPLY.parents[1]
assert Path("/work/.resana-opensandbox").is_file()
assert json.loads(Path("/work/output/runtime.json").read_bytes())["task"] == "team-nav"
assert os.environ["FORI_TEST_PG_ADMIN"].endswith("@127.0.0.1:25580/postgres")
assert os.environ["FORI_ENV"] == "test"
assert os.environ["FORI_APPLY_URL"] == "http://127.0.0.1:25587"

pytestmark = [pytest.mark.integration, pytest.mark.anyio]
STEPS = (
    "ready", "board", "menus", "listing", "phone", "code", "questions", "calendar",
    "save", "draft", "submit", "submitted", "fix", "result", "corrected", "done",
)
RECORDS = ("draft", "submitted", "corrected")


def checkpoint(key, step, records, counts):
    assert key in receipt.MATRIX and step in (*STEPS, "fixture", "complete")
    report = json.loads(receipt.OUT.read_bytes())
    row = report["apply"]
    row["phase"] = "browser"
    row["views"][key] = {"step": step, "records": list(records), **counts}
    receipt.save(report)


@asynccontextmanager
async def process(*command, env, cwd, startup=False):
    child = await asyncio.create_subprocess_exec(
        *command, cwd=cwd, env=env, stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT if startup else asyncio.subprocess.DEVNULL,
    )
    try:
        yield child
    finally:
        if child.returncode is None:
            child.terminate()
            try:
                await asyncio.wait_for(child.wait(), 5)
            except TimeoutError:
                child.kill()
                await child.wait()


async def ready(site, key):
    """Distinguish an exited standalone server from transport and route failures."""
    status, issue = 0, "not-ready"
    checkpoint(key, "ready", [], {"health_status": status})
    async with AsyncClient(trust_env=False, timeout=3, follow_redirects=False) as client:
        try:
            async with asyncio.timeout(30):
                while site.returncode is None:
                    try:
                        response = await client.get(os.environ["FORI_APPLY_URL"] + "/api/healthz")
                        status = response.status_code
                        if status != 200:
                            issue = "http"
                            break
                        if response.json() != {"status": "ok"}:
                            issue = "unexpected-body"
                            break
                        return
                    except ConnectError:
                        issue = "connect"
                    except TimeoutException:
                        issue = "request-timeout"
                    except HTTPError:
                        issue = "http-transport"
                    except ValueError:
                        issue = "invalid-json"
                        break
                    await asyncio.sleep(0.25)
        except TimeoutError:
            pass
    if site.returncode is not None:
        # Only classify a process that exited before any applicant traffic.
        try:
            startup = await asyncio.wait_for(site.stdout.read(16384), 2)
        except TimeoutError:
            startup = b""
        codes = ("EADDRINUSE", "EADDRNOTAVAIL", "MODULE_NOT_FOUND", "ERR_REQUIRE_ESM", "ENOENT")
        issue = next((code for code in codes if code.encode() in startup), "server-exit")
    checkpoint(key, "ready", [], {
        "health_status": status, "startup": issue, "web_exit": site.returncode,
    })
    pytest.fail("Apply standalone did not become healthy")


@asynccontextmanager
async def browser(app, key):
    config = uvicorn.Config(app, lifespan="off", access_log=False, log_level="warning", ws="none")
    server = uvicorn.Server(config)
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TZ", "CHROMIUM")}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            web = {
                **env, "HOSTNAME": "127.0.0.1", "PORT": "25587", "NODE_ENV": "production",
                "API_INTERNAL_URL": f"http://127.0.0.1:{listener.getsockname()[1]}",
                "APP_URL": os.environ["FORI_APPLY_URL"], "NEXT_TELEMETRY_DISABLED": "1",
            }
            standalone = APPLY / ".next/standalone/apps/apply"
            async with process("node", "server.js", env=web, cwd=standalone, startup=True) as site:
                await ready(site, key)
                async with process("node", "e2e/team-apply.mjs", env=env, cwd=APPLY) as driver:
                    yield driver
                    assert site.returncode is None
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, 10)


async def position(shop, language):
    question = "Can you work weekends?" if language == "en" else "آخر هفته‌ها می‌توانید کار کنید؟"
    async with shop.session() as db:
        opening = await db.get(Opening, shop.openings["here"])
        branch = await db.get(Branch, shop.branches["here"])
        job = await db.get(Requisition, shop.requisition)
        assert job and opening and branch and opening.branch_id == branch.id
        job.rule_set_version = 1
        rules = normalize_rules([
            {"type": "document_declared", "params": {"doc_type": "health_card"}},
            {"type": "custom_yes_no", "params": {"question": question}},
            {"type": "shift_coverage", "params": {"min_per_week": 3}},
        ])
        db.add(RuleSet(
            id=new_id("rls"), tenant_id=shop.org, requisition_id=shop.requisition,
            version=1, rules=rules_to_json(rules), ordering=["applied_at"], lint_version="local",
        ))
        return {"slug": opening.slug, "poster": branch.public_code}


async def inspect_record(shop, name, step, state):
    """Take fresh committed reads while the page waits before its next mutation."""
    async with shop.session() as db:
        session = (await db.scalars(select(ApplySession))).one()
        assert session.opening_id == shop.openings["here"] and session.channel == "web"
        assert session.phone_hash and session.requisition_id == shop.requisition
        corrected = step == "corrected"
        expected = {
            "legal_age_band": "adult", "document:health_card": "have", "custom:1": "yes",
            "shift_coverage": 5 if corrected else 1,
        }
        applied = select(FunnelEvent).where(FunnelEvent.kind == "applied")
        outbox = select(OutboxEvent).where(OutboxEvent.topic == "fori.application")
        notices = [json.loads(row.payload) for row in await db.scalars(outbox)]
        received = [notice for notice in notices if notice["type"] == "fori.application.received"]
        if step == "draft":
            assert session.step == "answers" and session.submitted_at is None
            draft = session.answers_partial
            assert draft["name"] == name and draft["shifts"] == ["morning"]
            assert draft["branch_prefs"] == [shop.branches["here"]]
            start = date.fromisoformat(draft["answers"]["earliest_start"]).isoformat()
            assert draft["answers"] == {**expected, "earliest_start": start}
            assert await db.scalar(select(Application.id)) is None
            assert await db.scalar(select(ScheduledMessage.id)) is None
            assert await db.scalar(applied) is None and not received
            state.update(session=session.id, start=start)
            return

        assert session.id == state["session"] and session.submitted_at and session.step == "submitted"
        applicant = (await db.scalars(select(Applicant))).one()
        assert applicant.name == name and applicant.legal_age_band == "adult"
        assert not applicant.pool_opt_in and applicant.phone_hash == session.phone_hash
        application = (await db.scalars(select(Application))).one()
        assert application.applicant_id == applicant.id and application.requisition_id == shop.requisition
        assert application.id == state.setdefault("application", application.id)
        assert application.source_channel == "link"
        assert application.branch_prefs == [shop.branches["here"]]
        assert application.shift_availability == ["morning"]
        assert application.answers == {**expected, "earliest_start": state["start"]}
        assert application.status == ("eligible" if corrected else "not_eligible")
        assert application.answers_fixed is corrected
        results = await db.scalars(select(EligibilityResult.trigger).where(
            EligibilityResult.application_id == application.id,
        ))
        assert sorted(results) == (["fix", "submit"] if corrected else ["submit"])
        # The funnel is anonymous. The transactional receipt carries the application ID.
        event = (await db.scalars(applied)).one()
        assert event.tenant_id == shop.org and event.requisition_id == application.requisition_id
        assert event.opening_id == session.opening_id and event.branch_id == shop.branches["here"]
        assert event.channel == application.source_channel and event.publication_id == application.publication_id
        [notice] = received
        assert notice["tenantid"] == shop.org and notice["subject"] == application.id
        data = notice["data"]
        assert data["application_id"] == application.id and data["requisition_id"] == shop.requisition
        assert data["branch_ids"] == application.branch_prefs and data["source"]["channel"] == "link"
        assert data["eligibility"] == "needs_review"  # The initial decision remains in the receipt after correction.
        ack = (await db.scalars(select(ScheduledMessage).where(ScheduledMessage.kind == "ack"))).one()
        assert ack.application_id == application.id and ack.status == "pending" and ack.attempts == 0
        assert ack.sent_at is None and ack.idempotency_key == f"{application.id}:ack"
        assert event.id == state.setdefault("applied", event.id)
        assert notice == state.setdefault("received", notice)
        assert ack.id == state.setdefault("ack", ack.id)


@pytest.mark.parametrize("language", ["en", "fa"])
@pytest.mark.parametrize("width", [375, 1440])
async def test_public_application(language, width, app, shop, core, monkeypatch):
    key = f"{language}-{width}"
    checkpoint(key, "fixture", [], {})
    clock.reset()
    name = "Alex Arman" if language == "en" else "امید بهاری"
    phone = "+989120000181"
    digits = str(secrets.randbelow(90000) + 10000)
    pending = set()
    sent = 0

    async def send_otp(*, destination, purpose, binding):
        nonlocal sent
        assert purpose == "fori_apply" and destination == phone and binding
        sent += 1
        challenge = new_id("otp")
        pending.add(challenge)
        return SimpleNamespace(id=challenge)

    async def verify_otp(*, otp_id, code):
        if otp_id in pending and code == digits:
            pending.remove(otp_id)
            return SimpleNamespace(verified=True)
        return None

    monkeypatch.setattr(core, "send_otp", send_otp, raising=False)
    monkeypatch.setattr(core, "verify_otp", verify_otp, raising=False)
    data = {
        **await position(shop, language), "language": language, "width": width,
        "name": name, "phone": phone, "digits": digits, "base": os.environ["FORI_APPLY_URL"],
    }
    state, records = {}, []
    current = "fixture"
    async with asyncio.timeout(110), browser(app, key) as driver:
        driver.stdin.write(json.dumps(data).encode() + b"\n")
        for step in STEPS:
            line = await driver.stdout.readline()
            assert line
            event = json.loads(line)
            counts = {k: event[k] for k in (
                "controls", "menus", "posts", "blocked", "page_errors",
                "english_reason_arabic_only", "line", "caller", "health_status",
            )}
            assert all(type(value) is int and 0 <= value < 10000 for value in counts.values())
            if event["step"] == "failed":
                checkpoint(key, current, records, counts)
                driver.stdin.close()
                await driver.wait()
                pytest.fail("Apply browser assertion")
            assert event["step"] == step
            current = step
            checkpoint(key, step, records, counts)
            if step in RECORDS:
                await inspect_record(shop, name, step, state)
                records.append(step)
                checkpoint(key, step, records, counts)
                driver.stdin.write(b"ok\n")
                await driver.stdin.drain()
        driver.stdin.close()
        assert await driver.wait() == 0
    assert sent == 1 and not pending and not core.notices
    assert counts["health_status"] == 200
    assert tuple(records) == RECORDS and counts["controls"] >= 20
    assert counts["posts"] == 5 and counts["menus"] == 2
    assert counts["blocked"] == counts["page_errors"] == counts["line"] == 0
    checkpoint(key, "complete", records, counts)

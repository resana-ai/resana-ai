"""Collect in Core's tests/integration directory in an isolated career-model job."""

import asyncio
from contextlib import asynccontextmanager
from datetime import time
from functools import partial
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import asyncpg
import httpx
import pytest
from harness import ROOT, authorize
from sqlalchemy.engine import make_url

from resana_core.registry import load_file
from resana_core.settings import LlmModel, LlmProvider, Settings

from actions import PRODUCT, changed, snapshot
from exercise import (
    ADDRESSES, API, ASGI, BACKEND, REPO, SOURCE, WEB, account, basic_env, manifests, process, ready,
)
from flows import STUDIO, job_feed
from model_turn import DIAGNOSTIC, ENDPOINT, LOCAL, MODEL, RESULT, Evidence, action, label, observed_chat, wanted
from paired import only

CPU_SECONDS = 420


def require_job():
    if not __debug__ or ROOT != Path("/work/src/resana-core") or Path.cwd() != ROOT:
        raise RuntimeError("Use the isolated career-model launcher")
    assert Path("/work/.resana-opensandbox").is_file()
    assert json.loads(Path("/work/output/runtime.json").read_text())["task"] == "career-model"
    assert PRODUCT in {"jaryan", "masir", "jooya"} and not RESULT.exists()
    assert not Path("/work/output/career.json").exists()
    assert not any(os.environ.get(k) for k in (
        "OPENROUTER_API_KEY", "OPENAI_API_KEY", "CORE_AI_OPENROUTER_API_KEY", "CORE_LLM_PROVIDERS",
        "GITHUB_TOKEN", "GH_TOKEN", "CORE_TEST_DEX_BINARY",
    ))
    pg = make_url(os.environ["CORE_TEST_POSTGRES"])
    assert (pg.host, pg.port, pg.database) == ("127.0.0.1", 25580, "career_core")
    assert os.environ["CORE_TEST_REDIS"] == "redis://127.0.0.1:25581/0"
    assert os.environ["CORE_TEST_MAILPIT"] == "http://127.0.0.1:25583"
    assert os.environ["CORE_TEST_SMTP_PORT"] == "25582"


require_job()


@pytest.fixture(scope="session")
def settings(settings: Settings) -> Settings:
    """One unpriced loopback model, normal application schemas and tool discovery."""
    assert settings.env == "test" and settings.ai_free_models_only and settings.ai_pii_masking
    assert not settings.openrouter_key() and not settings.llm_providers
    assert not settings.embedding_provider and not settings.otel_endpoint
    assert not settings.agents_embedded
    provider = LlmProvider(
        name=LOCAL, base_url=ENDPOINT, external=False, max_concurrency=1, timeout_seconds=CPU_SECONDS,
        models=[LlmModel(id=MODEL, structured="json_schema")],
    )
    return settings.model_copy(update={
        "llm_providers": [provider], "ai_model_allow": [MODEL], "ai_catalog_refresh_hours": 0,
        "ai_cache_ttl_seconds": 0, "ai_trace_content": False, "ai_max_candidates": 1,
        "ai_json_retries": 0, "ai_timeout_seconds": CPU_SECONDS,
        "agents_max_output_tokens": 512, "agents_model_seconds": CPU_SECONDS,
        "agents_first_attempt_seconds": CPU_SECONDS, "agents_lease_seconds": 2 * CPU_SECONDS + 60,
    })


@asynccontextmanager
async def product_api(proof):
    # Keep the original no-model product_api guard and its test environment intact.
    core = proof.core
    cfg = core.rt.settings
    router = core.rt.ai.router
    assert cfg.env == "test" and cfg.public_url == cfg.issuer == core.base_url
    assert core.base_url == f"http://127.0.0.1:{urlsplit(core.base_url).port}"
    assert not cfg.kafka_bootstrap and not cfg.ai_catalog_refresh_hours
    assert cfg.smtp_host == "127.0.0.1" and cfg.smtp_port == 25582
    assert core.mailpit.api == "http://127.0.0.1:25583"
    assert router.configured and not router.any_external() and router.catalog.get(MODEL) is None
    model, = router.static_models
    assert (model.id, model.provider, model.base_url) == (MODEL, LOCAL, ENDPOINT)
    assert model.tools and model.json_schema and not model.external and not model.api_key_env
    assert model.prompt_price == model.completion_price == 0
    spec = (await core.rt.registry()).products[PRODUCT]
    assert spec.api_url == API and spec.mcp["url"] == API + "/mcp/" and spec.mcp["audience"] == PRODUCT
    api, = [c for c in load_file(SOURCE).oidc_clients if c.client_id == PRODUCT + "-api"]
    url = make_url(cfg.database_url)
    assert (url.host, url.port, url.database) == ("127.0.0.1", 25580, "career_core")
    url = url.set(database="career_" + PRODUCT)
    assert not (REPO / BACKEND / ".env").exists()
    env = {
        **basic_env(), **ADDRESSES, "ENVIRONMENT": "test", "ENV": "test",
        "APP_URL": WEB, "PUBLIC_WEB_URL": WEB, "PUBLIC_API_URL": API, "API_INTERNAL_URL": API,
        "CORE_ISSUER": core.base_url, "CORE_API_URL": core.base_url,
        "CORE_JWKS_URL": core.base_url + "/.well-known/jwks.json",
        "CORE_CLIENT_ID": api.client_id, "CORE_CLIENT_SECRET": os.environ[api.secret_variable()],
        "SESSION_SECRET": secrets.token_hex(32), "KAFKA_BOOTSTRAP": "", "OPENSEARCH_URL": "",
        "JOOYA_AI_ENABLED": "true" if PRODUCT == "jooya" else "false",
        "MASIR_AI_ENABLED": "false", "REGISTER_WITH_PLATFORM": "false",
        "REDIS_URL": "redis://127.0.0.1:25581/1", "DATABASE_URL": url.render_as_string(hide_password=False),
        "DB_POOL_SIZE": "2", "DB_MAX_OVERFLOW": "1", "OMP_THREAD_LIMIT": "1",
    }
    python = REPO / ".venv/bin/python"
    db = await asyncpg.connect(url.set(drivername="postgresql").render_as_string(hide_password=False))
    try:
        assert await db.fetchval("select current_database()") == "career_" + PRODUCT
        proof.mark("migrations")
        await db.execute("create extension if not exists pg_trgm")
        async with process(REPO / BACKEND, env, python, "-m", "alembic", "upgrade", "head") as migration:
            assert await migration.wait() == 0
        proof.mark("api")
        async with process(
            REPO / BACKEND, env, python, "-m", "uvicorn", ASGI, "--host", "127.0.0.1",
            "--port", "25585", "--no-access-log",
        ) as server:
            await ready(server, API + "/readyz", 200)
            yield db, url
    finally:
        await db.close()


async def jaryan(proof, db, owner, other, url):
    uid, (first, second) = await job_feed(url, owner, other)
    baseline = await snapshot(db)
    assert len(baseline["tracker_items"]) == 1 and not baseline["saved_jobs"]
    for lang, name, instruction in (
        ("en", "save", f"Save the Jaryan job with ID {first} for later. Do not apply. "
         "Confirm briefly whether it was saved."),
        ("fa", "unsave", f"در جریان، فقط آگهی با شناسه {first} را از فهرست ذخیره‌هایم حذف کن. "
         "کوتاه بگو آیا حذف شد."),
    ):
        if not wanted(name, lang):
            continue
        proof.start(name, lang)
        if DIAGNOSTIC == "unsave-fa":
            proof.mark("signed-in-prerequisite")
            token = await authorize(
                proof.core, owner.browser, "jaryan-web", "openid profile email jaryan.saved:write",
            )
            async with httpx.AsyncClient(base_url=API, trust_env=False, timeout=20) as person:
                saved = await person.post(
                    "/v1/me/saved", headers={"Authorization": "Bearer " + token}, json={"job_id": str(first)},
                )
                assert saved.status_code == 201 and saved.json()["job_id"] == str(first)
            # The HTTP dependency commits after yielding to the handler. Our independent
            # connection can still see the unchanged baseline when the 201 arrives.
            started = asyncio.get_running_loop().time()
            prepared = await snapshot(db)
            visibility = proof.row["save_visibility"] = {
                "first_changed": sorted(t for t in baseline if prepared[t] != baseline[t]),
                "rechecks": 0,
            }
            if prepared == baseline:
                try:
                    async with asyncio.timeout(2):
                        while prepared == baseline:
                            await asyncio.sleep(0.05)
                            prepared = await snapshot(db)
                            visibility["rechecks"] += 1
                except TimeoutError:
                    visibility["timeout"] = True
            tables = sorted(t for t in baseline if prepared[t] != baseline[t])
            visibility.update(
                elapsed_ms=round((asyncio.get_running_loop().time() - started) * 1000),
                changed=tables, unexpected=[t for t in tables if t != "saved_jobs"],
                saved_count=len(prepared["saved_jobs"]),
            )
            proof.mark("signed-in-prerequisite")
            changed(baseline, prepared, "saved_jobs")
            record, = prepared["saved_jobs"]
            assert record["user_id"] == uid and record["job_id"] == first
            proof.row["signed_in_save"] = True
        async with action(proof, db, owner, instruction, name + "_job", {"job_id": str(first)}) as check:
            before, after, result = check
            changed(before, after, "saved_jobs")
            if name == "save":
                row, = after["saved_jobs"]
                assert (row["user_id"], row["job_id"]) == (uid, first)
                assert result["saved"] and not result["already_saved"]
            else:
                assert after == baseline
    for lang, choice, detail in (
        ("en", "reject", "The number of workdays is incorrect."),
        ("fa", "approve", "تعداد روزهای کاری آگهی درست نیست."),
    ):
        if not wanted(choice, lang):
            continue
        proof.start(choice, lang)
        message = (
            f"Report the Jaryan job with ID {second} anonymously for incorrect information. "
            f'Use this exact description: "{detail}" Wait for my approval.'
            if lang == "en" else
            f"آگهی جریان با شناسه {second} را به دلیل اطلاعات نادرست به صورت ناشناس گزارش کن. "
            f"توضیح دقیقاً «{detail}» باشد. منتظر تأیید من بمان."
        )
        expected = {"job_id": str(second), "anonymous": True, "reason": "wrong_info", "description": detail}
        async with action(proof, db, owner, message, "report_job", expected, choose=choice) as check:
            before, after, _ = check
            assert before == baseline
            if choice == "reject":
                assert after == before
            else:
                changed(before, after, "job_reports", "review_items")
                report, = after["job_reports"]
                review, = after["review_items"]
                assert report["user_id"] == uid and report["job_id"] == review["job_id"] == second
                assert report["is_anonymous"] and report["reason"] == "wrong_info"
                assert report["description"] == detail and report["status"] == review["status"] == "pending"
                assert review["origin"] == "report" and review["assigned_to"] is None


def correction_checks(lang, original, target, body):
    """Isolate deviations without copying either the sentence or individual words."""
    proposal = body.get("proposal")
    text = proposal if isinstance(proposal, str) else ""
    flags = {
        "notes_empty": body.get("notes") == [],
        "missing_empty": body.get("missing") == [],
        "exact": bool(re.fullmatch(target, text)),
        "changed": bool(text and text != original),
        "period": text.endswith("."),
        "same_words_ignoring_case_punctuation": False,
    }
    words = re.findall(r"\w+", text.casefold())
    if lang == "en":
        flags.update(
            pronoun_case=text.startswith("I "),
            proper_noun_case=bool(re.search(r"\bPython\b", text)),
            tense=bool(re.search(r"\bpracti[cs]ed\b", text, re.I)),
            agreement=bool(re.search(r"\bit was helpful\b", text, re.I)),
            same_words_ignoring_case_punctuation=words in (
                "i practised python this week and it was helpful".split(),
                "i practiced python this week and it was helpful".split(),
            ),
        )
    else:
        flags.update(
            corrected_spelling="تمرین" in words and "تمیرن" not in words,
            original_spelling="تمیرن" in words,
            corrected_form="تمرین" in words,
            words=len(words),
            surrounding_exact=words[:3] + words[4:] == "این هفته پایتون کردم و مفید بود".split(),
            proper_noun="پایتون" in words,
            same_words_ignoring_case_punctuation=words == "این هفته پایتون تمرین کردم و مفید بود".split(),
        )
    return flags


async def masir(proof, db, owner):
    scopes = "openid profile email core.ai:use masir.goals:read"
    if DIAGNOSTIC == "quiet-hours-fa":
        scopes += " masir.settings:write"
    token = await authorize(proof.core, owner.browser, "masir-web", scopes)
    headers = {"Authorization": "Bearer " + token}
    for lang, field, original, target in (
        ("en", "Note", "i practised python this week and it were helpful.",
         r"I practi[cs]ed Python this week,? and it was helpful\."),
        ("fa", "یادداشت", "این هفته پایتون تمیرن کردم و مفید بود.",
         r"این هفته،? پایتون تمرین کردم و مفید بود\."),
    ):
        if not wanted("correct", lang):
            continue
        proof.start("correct", lang)
        before = await snapshot(db)
        proof.mark("refine")
        async with observed_chat(proof):
            proposal = await owner.browser.post(
                "/platform/v1/ai/refine", headers={**headers, "X-Resana-Org": owner.org_id},
                json={"product": "masir", "surface": "week.reflection", "locale": lang,
                      "field": field, "text": original, "action": "fix", "facts": {"done": []}},
                timeout=70,
            )
        proof.row["http"] = proposal.status_code
        if proposal.status_code == 200:
            proof.row["correction"] = correction_checks(lang, original, target, proposal.json())
        assert await snapshot(db) == before
        await proof.meter("refine", product="masir", org=owner.org_id)
        proof.mark("correction")
        assert proposal.status_code == 200
        body = proposal.json()
        assert body["status"] == "ok" and body["model"] == MODEL
        assert body["notes"] == body["missing"] == [] and re.fullmatch(target, body["proposal"])
        proof.passed()

    if DIAGNOSTIC == "correct-fa":
        return
    async with httpx.AsyncClient(base_url=API, headers=headers, trust_env=False, timeout=20) as person:
        async def read():
            response = await person.get("/api/v1/me/settings/notifications")
            assert response.status_code == 200
            data = response.json()
            assert data.pop("user_id") == owner.user_id
            return data

        current = initial = await read()
        assert initial["quiet_hours_start"] == "22:30:00" and initial["quiet_hours_end"] == "07:30:00"
        for lang, message, start, end in (
            ("en", "Change only my Masir reminder quiet hours to 22:00 through 08:00. "
             "Briefly confirm the saved times in 24-hour format.", "22:00", "08:00"),
            ("fa", "فقط ساعت سکوت یادآورهای مسیر را به ۲۲:۳۰ تا ۰۷:۳۰ تغییر بده. "
             "ساعت‌های ثبت‌شده را به صورت ۲۴ ساعته تأیید کن.", "22:30", "07:30"),
        ):
            if not wanted("quiet-hours", lang):
                continue
            proof.start("quiet-hours", lang)
            if DIAGNOSTIC == "quiet-hours-fa":
                proof.mark("signed-in-prerequisite")
                saved = await person.put("/api/v1/me/settings/notifications", json={
                    "quiet_hours_start": "22:00", "quiet_hours_end": "08:00",
                })
                assert saved.status_code == 200
                current = await read()
                assert current == {**initial, "quiet_hours_start": "22:00:00", "quiet_hours_end": "08:00:00"}
                proof.row["signed_in_quiet_hours"] = True
            values = {"quiet_hours_start": start, "quiet_hours_end": end}
            async with action(proof, db, owner, message, "update_reminder_settings", values) as check:
                before, after, result = check
                changed(before, after, "nudge_settings")
                row, = before["nudge_settings"]
                updated, = after["nudge_settings"]
                assert row["user_id"] == owner.user_id and not after["user_notifications"]
                only(row, updated, **{k: time.fromisoformat(v) for k, v in values.items()})
                current = {**current, **{k: v + ":00" for k, v in values.items()}}
                fresh = await authorize(proof.core, owner.browser, "masir-web", scopes)
                person.headers["Authorization"] = "Bearer " + fresh
                assert result["result"] == current == await read()
        if DIAGNOSTIC == "quiet-hours-en":
            assert current == {**initial, "quiet_hours_start": "22:00:00", "quiet_hours_end": "08:00:00"}
        else:
            assert current == initial


@asynccontextmanager
async def prepare_for_rewrite(proof, db, person, key):
    """A human prepares the prerequisite card in a separate writing diagnostic."""
    assert DIAGNOSTIC in {"letter-en", "letter-fa"}
    before = await snapshot(db)
    proof.mark("signed-in-prerequisite")
    response = await person.post(f"opportunities/{key}/prepare")
    assert response.status_code == 200
    after = await snapshot(db)
    card, = after["approval_cards"]
    assert response.json()["approval_card_id"] == str(card["id"])
    assert response.json()["package_id"] == str(card["package_id"])
    proof.row["signed_in_prepare"] = True
    yield before, after, None


_LETTER_CHECK = """
import json
import sys
from jooya_api.ai.letter import letter_problems
print(json.dumps(letter_problems(**json.load(sys.stdin))))
"""
_PROBLEMS = {"length", "contact", "placeholder", "number", "years", "degree", "requirement", "term"}


async def letter_diagnostic(response, *, lang, title, company, facts):
    """Independently classify the buffered CPU text. Core may transform it before delivery."""
    content = response["choices"][0]["message"].get("content")
    if not isinstance(content, str):
        return {"text": False}
    letter = re.sub(r"<think>.*?</think>", "", content, flags=re.S | re.I).strip().strip('"«»').strip()
    summary = {
        "text": True,
        "role": bool(re.search(r"\bedit\w*" if lang == "en" else "ویراست|ویرایش", letter, re.I)),
        "work": bool(re.search(r"\b(?:article|headline|monthly)" if lang == "en"
                               else "مقال|تیتر|عنوان|ماهانه|ماهنامه", letter, re.I)),
        "closing_slot": bool(re.search(r"[\[<{][^<\[{\n]{0,60}[\]}>]\s*[.,!،]?\s*$", letter)),
    }
    # Use Jooya's own validator in its own environment. No arguments, text or logs in the receipt.
    try:
        check = await asyncio.to_thread(
            subprocess.run, [str(REPO / ".venv/bin/python"), "-c", _LETTER_CHECK],
            input=json.dumps(dict(letter=letter, facts=facts, title=title, company=company)).encode(),
            cwd=REPO / BACKEND, env=basic_env(), timeout=12, check=True,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        problems = json.loads(check.stdout)
        if isinstance(problems, list):
            summary["validator"] = [label(p, _PROBLEMS) for p in problems]
    except (ValueError, OSError, subprocess.SubprocessError):
        summary["validator_unavailable"] = True
    return summary


async def jooya(proof, db, owner):
    scopes = ("openid profile email jooya.settings:read jooya.settings:write "
              "jooya.opportunities:read jooya.applications:read jooya.applications:write "
              "jooya.approvals:read jooya.approvals:write")
    token = await authorize(proof.core, owner.browser, "jooya-web", scopes)
    async with httpx.AsyncClient(
        base_url=API + "/v1/", headers={"Authorization": "Bearer " + token}, trust_env=False, timeout=20,
    ) as person:
        profile = await person.post("seekers/onboard", json={
            "target_roles": ["Journal Editor", "ویراستار نشریه"], "skills": ["Editing"], "primary_channel": "web",
        })
        assert profile.status_code == 201 and profile.json()["user_id"] == owner.user_id
        assert profile.json()["autonomy_level"] == "act_with_approval"
        seeker = UUID(profile.json()["id"])
        fact = await person.post("seekers/me/facts", json={
            "category": "experience", "content": "I edit articles for a monthly journal and check headlines.",
        })
        assert fact.status_code == 201 and fact.json()["source"] == "user_explicit"
        style = await person.put("seekers/me/letters", json={"length": "short", "tone": "plain"})
        assert style.status_code == 200 and style.json()["length"] == "short"

        # A synthetic feed, without a recipient, a contact URL, or a Core opening.
        feed = (("en", uuid4(), "Journal Editor", STUDIO), ("fa", uuid4(), "ویراستار نشریه", "نشریه نمونه"))
        for _, key, title, company in feed:
            await db.execute("""
                insert into opportunities (
                    id,seeker_id,job_posting_id,cluster_key,title,company_name,remote_type,
                    salary_currency,match_score,strengths,gaps,status,source,raw_posting,
                    search_text,created_at,updated_at
                ) values (
                    $1,$2,$3,$3,$4,$5,'any','IRR',78,'[]','[]','discovered',
                    'external_forwarded',$6,$7,now(),now()
                )""", key, seeker, "example_" + key.hex, title, company,
                json.dumps({"title": title, "description": "Editing a monthly journal."}),
                " ".join(part.replace(" ", "").casefold() for part in (title, company)))

        for lang, key, title, company in feed:
            if not (wanted("draft", lang) or wanted("letter", lang)):
                continue
            writing_only = not wanted("draft", lang)
            proof.start("letter" if writing_only else "draft", lang)
            message = (
                f"Prepare my application for the Jooya opportunity with ID {key} as a draft. "
                "Leave it for my review. Do not send anything. Confirm draft and sending status briefly."
                if lang == "en" else
                f"در جویا فقط پیش‌نویس درخواست برای فرصت با شناسه {key} را برای بررسی خودم آماده کن. "
                "ارسال نکن. کوتاه بگو پیش‌نویس آماده است یا نه و آیا چیزی فرستاده شده."
            )
            prepare = (
                prepare_for_rewrite(proof, db, person, key) if writing_only else
                action(proof, db, owner, message, "prepare_application", {"opportunity_id": str(key)})
            )
            async with prepare as check:
                before, after, _ = check
                changed(before, after, "opportunities", "application_packages", "application_submissions",
                        "approval_cards", "action_ledger")
                for table in ("application_packages", "application_submissions", "approval_cards", "action_ledger"):
                    assert len(after[table]) == len(before[table]) + 1
                    assert all(r in after[table] for r in before[table])
                assert [j for j in before["opportunities"] if j["id"] != key] == [
                    j for j in after["opportunities"] if j["id"] != key
                ]
                opening, = [r for r in after["opportunities"] if r["id"] == key]
                assert opening["status"] == "preparing" and opening["title"] == title
                package, = [r for r in after["application_packages"] if r["opportunity_id"] == key]
                sub, = [r for r in after["application_submissions"] if r["package_id"] == package["id"]]
                card, = [r for r in after["approval_cards"] if r["submission_id"] == sub["id"]]
                assert card["seeker_id"] == package["seeker_id"] == sub["seeker_id"] == seeker
                assert package["cover_letter"] and card["decision"] == "pending" and sub["status"] == "draft"
                entry, = [e for e in after["action_ledger"] if e not in before["action_ledger"]]
                assert entry["action_type"] == "package_prepared" and entry["target_id"] == str(key)
                assert json.loads(entry["details"])["requested_by"] == ("user" if writing_only else "agent")

            if not wanted("letter", lang):
                continue
            if not writing_only:
                proof.start("letter", lang)
                fresh = await authorize(proof.core, owner.browser, "jooya-web", scopes)
                person.headers["Authorization"] = "Bearer " + fresh
            path = f"approvals/{card['id']}/"
            proof.mark("rewrite")
            inspect = partial(
                letter_diagnostic, lang=lang, title=title, company=company,
                facts=[r["content"] for r in after["user_facts"] if r["user_id"] == owner.user_id],
            )
            async with observed_chat(proof, check_candidate=inspect):
                proposal = await person.post(path + "draft", json={"language": lang}, timeout=110)
            proof.row["http"] = proposal.status_code
            if proposal.is_error:
                try:
                    error = proposal.json()
                except ValueError:
                    error = {}
                proof.row["response_code"] = label(
                    error.get("code") if isinstance(error, dict) else None,
                    {"draft-refused", "fact-lock", "ai-unavailable", "not-found", "validation-error"},
                )
            assert await snapshot(db) == after
            # Jooya's service call omits the org header. It still creates a real
            # Core call record, without a per-org charge or an invented run ID.
            await proof.meter("chat", product="jooya")
            proof.mark("proposal-quality")
            assert proposal.status_code == 200
            letter = proposal.json()["letter"].strip()
            proof.row["quality"] = {
                "length": 80 <= len(letter) <= 2000,
                "new_text": letter != package["cover_letter"].strip(),
                "no_links_digits_or_markup": not re.search(r"\d|@|https?://|[<>{}\[\]]|<think", letter, re.I),
                "locale": not re.search("[آ-ی]", letter) if lang == "en" else bool(re.search("[آ-ی]", letter)),
                "role": bool(re.search(r"\bedit\w*" if lang == "en" else "ویراست|ویرایش", letter, re.I)),
                "work": bool(re.search(r"\b(?:article|headline|monthly)" if lang == "en"
                                      else "مقال|تیتر|عنوان|ماهانه|ماهنامه", letter, re.I)),
            }
            proof.mark("proposal-quality")
            assert 80 <= len(letter) <= 2000 and letter != package["cover_letter"].strip()
            assert not re.search(r"\d|@|https?://|[<>{}\[\]]|<think", letter, re.I)
            if lang == "en":
                assert not re.search("[آ-ی]", letter)
                assert re.search(r"\bedit\w*", letter, re.I) and re.search(r"\b(?:article|headline|monthly)", letter, re.I)
            else:
                assert re.search("ویراست|ویرایش", letter) and re.search("مقال|تیتر|عنوان|ماهانه|ماهنامه", letter)
            proof.mark("unsent")
            summary = await person.get(path + "summary")
            assert summary.status_code == 200
            waiting = summary.json()
            assert waiting["text"] == package["cover_letter"].strip() and waiting["status"] == "pending"
            assert waiting["sends"] is False and not waiting["shares"]
            assert await snapshot(db) == after
            if lang == "en":
                declined = await person.post(path + "decision", json={"decision": "rejected"})
                assert declined.status_code == 200 and declined.json()["status"] == "cancelled"
            proof.passed()
        final = await snapshot(db)
        expected_statuses, expected_decisions = ["cancelled", "draft"], ["pending", "rejected"]
        if DIAGNOSTIC:
            expected_statuses, expected_decisions = (
                (["cancelled"], ["rejected"]) if DIAGNOSTIC == "letter-en" else (["draft"], ["pending"])
            )
        assert sorted(s["status"] for s in final["application_submissions"]) == expected_statuses
        assert sorted(c["decision"] for c in final["approval_cards"]) == expected_decisions


async def test_career_with_local_model(core):
    proof = Evidence(core)
    proof.mark("preflight")
    async with product_api(proof) as (db, url):
        proof.mark("sign-up")
        async with account(core, "Practice Desk") as owner:
            proof.mark("fixtures")
            if PRODUCT == "jaryan":
                async with account(core, "Separate Desk") as other:
                    assert other.org_id != owner.org_id and other.user_id != owner.user_id
                    await jaryan(proof, db, owner, other, url)
            elif PRODUCT == "masir":
                await masir(proof, db, owner)
            else:
                await jooya(proof, db, owner)
            await proof.finish()

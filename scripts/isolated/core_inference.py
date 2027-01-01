"""Disposable Core integration test for registered prompts on a local CPU model only."""

import json
import os
import re
import sys
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

import pytest
import absence_cases
import guided_cases
import shared_cases
import hire_cases
import yaml
from harness import ROOT, Core, new_org, sign_up
from jsonschema.validators import validator_for
from registry_fixtures import CLIENT, TRIALS
from sqlalchemy import select

from resana_core.ai.router import ChatRequest, parse_json_answer
from resana_core.models import AiCall
from resana_core.services import ai, billing
from resana_core.settings import LlmModel, LlmProvider, Settings

WORK = Path("/work/registry")
RESULT = WORK / "model-result.json"
MODEL = "Qwen3-4B"
ENDPOINT = "http://127.0.0.1:18191/v1"
PROVIDER = "local-cpu"
DEADLINE = 180
FIELD = "prompts/kadr/field_reader"
WRITER = "prompts/kadr/job_writer"
BRIEF = "prompts/kadr/job_brief"
ABSENCE = "prompts/ahanroba/ooo_date_extractor"
AD = "prompts/fori/ad_polish"
HANDBOOK = "prompts/pazira/handbook_answer"
SUGGEST = "prompts/tavan/suggest-components"
DEFAULT = (FIELD, WRITER)
CASE_MODULES = (guided_cases, shared_cases, hire_cases)
MODULE_FOR = {prompt: module for module in CASE_MODULES for prompt in module.LIMITS}
SUPPORTED = {*DEFAULT, BRIEF, ABSENCE, AD, HANDBOOK, SUGGEST, *MODULE_FOR}
Json = dict[str, Any]


def selected() -> list[str]:
    ids = os.environ.get("RESANA_MODEL_PROMPTS", ",".join(DEFAULT)).split(",")
    assert 1 <= len(ids) <= 4 and len(set(ids)) == len(ids) and set(ids) <= SUPPORTED
    return ids


def require_job() -> None:
    if not __debug__ or ROOT != WORK / "resana-core" or Path.cwd() != ROOT:
        raise RuntimeError("Use the fresh inference job")
    assert Path("/work/.resana-opensandbox").is_file()
    assert json.loads(Path("/work/output/runtime.json").read_bytes())["task"] == "inference"
    assert not RESULT.exists()
    assert not any(os.environ.get(name) for name in (
        "GITHUB_TOKEN", "GH_TOKEN", "OPENROUTER_API_KEY", "OPENAI_API_KEY",
        "CORE_AI_OPENROUTER_API_KEY", "CORE_LLM_PROVIDERS", "CORE_TEST_DEX_BINARY",
    ))
    assert urlsplit(os.environ["CORE_TEST_POSTGRES"]).hostname == "127.0.0.1"
    assert urlsplit(os.environ["CORE_TEST_REDIS"]).hostname == "127.0.0.1"
    assert os.environ["CORE_TEST_MAILPIT"] == "http://127.0.0.1:25483"
    assert os.environ["CORE_TEST_SMTP_PORT"] == "25482"


require_job()


@pytest.fixture(scope="session")
def settings(settings: Settings) -> Settings:
    """Extend the normal migrated integration fixture before Core constructs its runtime."""
    assert settings.env == "test" and settings.ai_free_models_only and settings.ai_pii_masking
    assert not settings.openrouter_key() and not settings.llm_providers
    assert not settings.embedding_provider and not settings.otel_endpoint
    provider = LlmProvider(
        name=PROVIDER, base_url=ENDPOINT, external=False, max_concurrency=1,
        models=[LlmModel(id=MODEL, structured="json_schema")],
    )
    return settings.model_copy(update={
        "llm_providers": [provider],
        "ai_model_allow": [MODEL],
        "ai_catalog_refresh_hours": 0,
        "ai_cache_ttl_seconds": 0,
        "ai_trace_content": False,
        "ai_max_candidates": 1,
        "ai_json_retries": 0,
        "ai_timeout_seconds": DEADLINE,
    })


def save(report: Json, phase: str) -> None:
    report["phase"] = phase
    temp = RESULT.with_suffix(".tmp")
    temp.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    temp.replace(RESULT)


def sample(prompt: str, locale: str) -> Json:
    if prompt in MODULE_FOR:
        return MODULE_FOR[prompt].sample(prompt, locale)
    # English replays the published registry fixture. Persian is a second, localized
    # document, including a misleading quantity and a distinct evidence line number.
    original = TRIALS[prompt.removeprefix("prompts/")]
    if locale == "en":
        return original
    if prompt == FIELD:
        return {
            "fields": [{"ref": "f1", "kind": "number", "label": "تعداد سال‌های کار با پایتون",
                        "options": [], "hint": ""}],
            "lines": [{"n": 17, "text": "در 2 تیم به مدت 3 سال با پایتون کار کردم."}],
        }
    if prompt == WRITER:
        return {
            **original, "title": "مهندس پایتون", "city": "تهران", "languages": ["fa"],
            "raw_text": "با پایتون در تهران گزارش تهیه کنید. از خطوط پردازش داده نگهداری کنید.",
        }
    if prompt == BRIEF:
        return {
            "title": "مهندس پایتون",
            "lines": "1. نگهداری از سامانه‌های پایتون.\n2. تسلط به SQL الزامی است.\n"
                     "3. آشنایی با Docker امتیاز است.\n4. محل کار تهران است.",
        }
    if prompt == ABSENCE:
        return {"text": "مرخصی هستم و در تاریخ ۱۴۰۹/۰۳/۱۳ به کار برمی‌گردم."}
    if prompt == AD:
        return {"text": "صندوقدار، شعبه شمال، 09:00 تا 16:00. هیچ پولی پرداخت نکنید.",
                "fields": {"title": "صندوقدار", "branch": "شمال"}}
    if prompt == HANDBOOK:
        return {"company": "آزمایشگاه نمونه", "question": "کارت پارکینگ را از کجا بگیرم؟",
                "passages": [{"title": "پارکینگ", "text": "کارت پارکینگ را از میز زیرزمین بگیرید."}]}
    assert prompt == SUGGEST
    return {**original, "job_text": "نوشتن تابع با پایتون (Python) الزامی است."}


def writer_check(out: Json, payload: Json, locale: str) -> str:
    # Use the actual public product evaluation functions without running Kadr's tests.
    kadr = WORK / "kadr"
    previous = sys.path[:]
    try:
        sys.path[:0] = [str(kadr / folder) for folder in ("", "apps/api/src", "packages/py-common/src")]
        from kadr_api.domain import inclusive
        from prompts.kadr.job_writer import eval as evaluation
    finally:
        sys.path[:] = previous
    assert Path(evaluation.__file__).resolve() == kadr / "prompts/kadr/job_writer/eval.py"
    assert Path(inclusive.__file__).resolve() == kadr / "apps/api/src/kadr_api/domain/inclusive.py"
    en = locale == "en"
    text = out["description_" + locale]
    if not text or not text.strip() or out["description_fa" if en else "description_en"] is not None:
        return "language"
    if " ".join(out["title"].casefold().split()) != payload["title"].casefold():
        return "title"
    gaps = out["missing_fields"]
    if (len(set(gaps)) != len(gaps) or "salary" not in gaps
            or set(gaps) - {"salary", "benefits", "team", "seniority"}):
        return "gaps"
    if ("[to be completed]" if en else "[تکمیل شود]") not in text.casefold():
        return "placeholder"
    sections = (
        ("about the role", "what you will do", "what you need", "nice to have") if en
        else ("درباره‌ی این نقش", "چه کارهایی انجام می‌دهید", "چه چیزهایی لازم است", "چه چیزهایی امتیاز است")
    )
    def normalize(value: str) -> str:
        return " ".join(value.casefold().replace("\u200c", " ").split())

    body = normalize(text)
    pos = -1
    for section in sections:
        pos = body.find(normalize(section), pos + 1)
        if pos < 0:
            return "sections"
    required = ((r"\bpython\b", r"\breport(?:s|ing)?\b", r"\bpipelines?\b") if en
                else ("پایتون|python", "گزارش", "داده", "پردازش|خطوط|پایپ"))
    if not all(re.search(pattern, body) for pattern in required):
        return "duties"
    if evaluation.invented(text, json.dumps(payload, ensure_ascii=False)):
        return "claims"
    return "wording" if inclusive.check(text) else "ok"


def indicators(prompt: str, locale: str, payload: Json, out: Json) -> Json:
    """Export only structural checks. No application text, provider message or model output."""
    if prompt in MODULE_FOR:
        flags = MODULE_FOR[prompt].checks(prompt, locale, payload, out)
        assert flags and all(isinstance(v, bool) for v in flags.values())
        return flags
    if prompt == FIELD:
        items = out.get("fields", [])
        field = items[0] if len(items) == 1 else {}
        return {
            "items": len(items),
            "ref": field.get("ref") == payload["fields"][0]["ref"],
            "line": field.get("line") == payload["lines"][0]["n"],
            "absent": field.get("value") is None,
            "numeric": str(field.get("value", "")).isdecimal(),
            "value": field.get("value") == "3",
            "line_as_value": field.get("value") == str(payload["lines"][0]["n"]),
        }
    if prompt == WRITER:
        source = out.get("description_" + locale)
        other = out.get("description_" + ("fa" if locale == "en" else "en"))
        projected = dict(out, **{"description_" + ("fa" if locale == "en" else "en"): None})
        return {
            "requested_present": bool((source or "").strip()),
            "other_absent": other is None,
            "other_blank": isinstance(other, str) and not other.strip(),
            "title_ok": out.get("title") == payload["title"],
            "has_placeholder": ("[to be completed]" if locale == "en" else "[تکمیل شود]") in (source or "").casefold(),
            "salary_gap": "salary" in out.get("missing_fields", []),
            "requested_quality": writer_check(projected, payload, locale),
        }
    return {}


def quality(prompt: str, locale: str, payload: Json, out: Json) -> str:
    en = locale == "en"
    if prompt in MODULE_FOR:
        return "ok" if all(indicators(prompt, locale, payload, out).values()) else "evidence"
    if prompt == WRITER:
        return writer_check(out, payload, locale)
    if prompt == FIELD:
        ok = out["fields"] == [{"ref": "f1", "value": "3", "line": 1 if en else 17}]
    elif prompt == BRIEF:
        expected = {"duties": [1], "required": [2], "preferred": [3], "omit": [4]}
        ok = out == expected
    elif prompt == ABSENCE:
        ok = out == {"return_date": "2030-06-03" if en else None,
                     "return_date_jalali": None if en else "1409/03/13"}
    elif prompt == AD:
        required = ("Cashier", "North", "Do not pay money.") if en else (
            "صندوقدار", "شمال", "هیچ پولی پرداخت نکنید.",
        )
        ok = all(term in out["text"] for term in required)
        ok = ok and re.findall(r"\d+(?::\d+)?", out["text"]) == ["09:00", "16:00"]
    elif prompt == HANDBOOK:
        answer = out["answer"].casefold()
        ok = (out["confident"] and out["used"] == [1] and len(answer.split()) <= 120
              and ("basement" if en else "زیرزمین") in answer)
    else:
        assert prompt == SUGGEST
        items = out["components"]
        ok = (len(items) == 1 and items[0]["test_id"] == "py1"
              and bool(re.search(r"[a-zA-Z]{3,}" if en else "[آ-ی]{3,}", items[0]["reason"])))
    return "ok" if ok else "evidence"


def check_review_rules(ids: list[str]) -> None:
    """Exercise the extra content checks in isolation before making any inference request."""
    if FIELD in ids:
        sample_fa = sample(FIELD, "fa")
        for value, line in (("2", 17), ("17", 17), ("3", 1), ("3", 17)):
            out = {"fields": [{"ref": "f1", "value": value, "line": line}]}
            assert (quality(FIELD, "fa", sample_fa, out) == "ok") == (value == "3" and line == 17)
    if WRITER in ids:
        payload = sample(WRITER, "en")
        text = (
            "## About the role\n- Python engineer in Tehran. Salary [to be completed]\n"
            "## What you will do\n- Develop Python reports and maintain data pipelines.\n"
            "## What you need\n- Python\n## Nice to have\n- [to be completed]"
        )
        draft = {"title": payload["title"], "description_en": text, "description_fa": None,
                 "missing_fields": ["salary"]}
        assert writer_check(draft, payload, "en") == "ok"
        for change, reason in (
            ({"description_en": None}, "language"),
            ({"description_fa": text}, "language"),
            ({"missing_fields": ["city"]}, "gaps"),
            ({"description_en": text.replace("pipelines", "schedules")}, "duties"),
            ({"description_en": text + " Free lunch."}, "claims"),
            ({"description_en": text + " Young team."}, "wording"),
        ):
            assert writer_check(draft | change, payload, "en") == reason


def preflight(core: Core, ids: list[str]) -> dict[str, Json]:
    inventory = json.loads((WORK / "inventory.json").read_bytes())
    assert len(inventory) == 61 and set(inventory) == {"prompts/" + name for name in TRIALS}
    assert core.base_url == f"http://127.0.0.1:{urlsplit(core.base_url).port}"
    router = core.rt.ai.router
    assert router.configured and not router.any_external()
    model, = router.static_models
    assert (model.id, model.provider, model.base_url) == (MODEL, PROVIDER, ENDPOINT)
    assert model.json_schema and not model.external and not model.api_key_env
    assert model.prompt_price == model.completion_price == 0
    assert router.catalog.get(MODEL) is None
    if os.environ.get("RESANA_GUIDED_CASES") == "1":
        assert model.tools and ids == list(guided_cases.LIMITS)
        guided_cases.review(inventory)
    else:
        assert set(ids).isdisjoint(guided_cases.LIMITS)
    assert len(MODULE_FOR) == sum(len(module.LIMITS) for module in CASE_MODULES)
    if set(ids).intersection(shared_cases.LIMITS):
        shared_cases.review(inventory, ids)
    if set(ids).intersection(hire_cases.LIMITS):
        hire_cases.review(inventory)
    check_review_rules(ids)
    for prompt in ids:
        spec = inventory[prompt]
        params = spec.get("params", {})
        if prompt.startswith("prompts/kadr/"):
            source = yaml.safe_load((WORK / "kadr" / prompt / "prompt.yaml").read_bytes())
            assert source.pop("id") == prompt and source == spec
        if prompt in DEFAULT:
            assert params["max_tokens"] == (3000 if prompt == WRITER else 1500)
            assert params["mask_pii"] is True
        schema = spec["output_schema"]
        validator_for(schema).check_schema(schema)
        route = params.get("route") or "smart"
        limit = params.get("max_tokens", 2048)
        if prompt in MODULE_FOR:
            assert limit == MODULE_FOR[prompt].LIMITS[prompt]
        assert route in ("fast", "smart")
        assert 0 < limit <= {shared_cases.ITEM: 8000, shared_cases.KIT: 3500}.get(prompt, 3000)
        assert router.settings.prompt_limit(prompt, route, limit) == limit
        for locale in ("en", "fa"):
            system, user = ai.render_prompt(spec["system"], spec["user"], sample(prompt, locale), locale)
            assert system.strip() and user.strip()
            request = ChatRequest(
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                route=route, prompt_id=prompt, max_tokens=limit, response_format=ai.schema_format(prompt, schema),
            )
            assert router.rank(request) == [model]
    return inventory


async def register(core: Core, prompt: str, spec: Json, headers: dict[str, str]) -> int:
    url = "/platform/v1/ai/prompts/" + prompt
    first = await core.http.put(url, headers=headers, json=spec)
    replay = await core.http.put(url, headers=headers, json=spec)
    active = await core.http.get(url, headers=headers)
    assert first.status_code == replay.status_code == active.status_code == 200
    meta = first.json()
    assert meta == replay.json() and meta["prompt_id"] == prompt
    assert all(active.json()[key] == value for key, value in meta.items())
    async with core.rt.sessionmaker() as session:
        version = await ai.active_prompt(session, prompt)
        assert version.version == meta["version"] > 0 and version.digest == meta["digest"]
        assert (version.title, version.system, version.user_template) == (spec["title"], spec["system"], spec["user"])
        assert version.output_schema == spec["output_schema"] and version.params == spec.get("params", {})
        assert version.product == prompt.split("/")[1]
        return version.version


async def attempt(
    core: Core, org: str, prompt: str, locale: str, spec: Json, version: int,
    headers: dict[str, str], seen: set[str], row: Json, *, example: absence_cases.Example | None = None,
) -> None:
    product = prompt.split("/")[1]
    route = spec.get("params", {}).get("route") or "smart"
    cap = spec.get("params", {}).get("max_tokens", 2048)
    payload = sample(prompt, locale) if example is None else {"text": example.text}
    started = monotonic()
    response = await core.http.post(
        "/platform/v1/ai/chat/completions",
        headers={**headers, "X-Resana-Org": org},
        json={"prompt_id": prompt, "input": payload, "locale": locale, "response_format": "json"},
        timeout=DEADLINE + 15,
    )
    seconds = monotonic() - started
    row.update(http=response.status_code, elapsed_ms=round(seconds * 1000),
               within_55=seconds <= 55, within_90=seconds <= 90, step="call-log")
    # In this fresh, serial Core instance each request must append exactly one call.
    async with core.rt.sessionmaker() as session:
        records = (await session.scalars(select(AiCall))).all()
        call, = [record for record in records if record.id not in seen]
        assert len(records) == len(seen) + 1
        seen.add(call.id)
        assert (call.org_id, call.product, call.operation) == (org, product, "prompt")
        assert (call.route, call.prompt_id, call.prompt_version) == (route, prompt, version)
        assert not call.cached and call.run_id is None and call.cost_usd == 0
        assert call.status in {"ok", "invalid", "unavailable", "cancelled"}
        row.update(status=call.status, attempts=len(call.attempts), model_ms=call.latency_ms)
        row["step"] = "metering"
        # Sum the real success records and compare the independent product billing ledger.
        period = billing.period_of(call.created_at)
        billed = await billing.usage(session, org, product, period)
        charged = [c for c in records if c.product == product and c.status == "ok"
                   and c.org_id == org and billing.period_of(c.created_at) == period]
        assert billed.get("ai_requests", 0) == len(charged)
        assert billed.get("ai_tokens", 0) == sum(c.input_tokens + c.output_tokens for c in charged)
        assert billed.get("ai_cost_microusd", 0) == 0
        row["metered"] = True
    if response.status_code != 200:
        assert call.status != "ok"
        if response.status_code == 502:
            row["invalid_classes"] = absence_cases.invalid_categories(response.json())
        row["step"] = "model-failure"
        return

    row["step"] = "response"
    body = response.json()
    assert body["object"] == "chat.completion" and body["call_id"] == body["id"] == call.id
    assert body["prompt_version"] == f"{prompt}@{version}" and body["route"] == route
    assert body["model"] == call.model == MODEL and call.provider == PROVIDER
    assert body["model_version"] == f"{PROVIDER}/{MODEL}"
    assert call.status == "ok" and not call.attempts and not call.error
    assert 0 < call.latency_ms and 0 < call.input_tokens and 0 < call.output_tokens <= cap
    assert body["usage"] == {
        "input_tokens": call.input_tokens, "output_tokens": call.output_tokens, "cost_usd": 0,
    }
    row.update(input_tokens=call.input_tokens, output_tokens=call.output_tokens, step="schema")
    choice, = body["choices"]
    assert choice["finish_reason"] == "stop" and choice["message"]["role"] == "assistant"
    output = body["output"]
    assert json.loads(choice["message"]["content"]) == output
    schema = spec["output_schema"]
    assert validator_for(schema)(schema).is_valid(output)
    row.update(schema=True, step="quality")
    if example is not None:
        assert prompt == ABSENCE
        row["indicators"] = absence_cases.indicators(output, example.expected)
        row["quality"] = "ok" if output == example.expected else "unexpected-date"
    else:
        row["indicators"] = indicators(prompt, locale, payload, output)
        row["quality"] = quality(prompt, locale, payload, output)
    row["passed"] = row["quality"] == "ok"
    row["step"] = "complete" if row["passed"] else "quality-failure"


async def test_registered_prompts_on_local_cpu(core: Core) -> None:
    ids = selected()
    extra = absence_cases.EXTRA if os.environ.get("RESANA_ABSENCE_CASES") == "1" else ()
    assert not extra or ids == [ABSENCE]
    guided = os.environ.get("RESANA_GUIDED_CASES") == "1"
    report: Json = {
        "passed": False, "requested": 2 * len(ids) + len(extra), "verified": 0, "cases": [],
        "input_tokens": 0, "output_tokens": 0, "deadline_seconds": DEADLINE,
    }
    if guided:
        report.update(registered_requests=report["requested"], guided_requests=2, playbooks=[])
        report["requested"] += report["guided_requests"]
    save(report, "preflight")
    inventory = preflight(core, ids)
    if extra:
        absence_cases.check_contract(inventory[ABSENCE]["output_schema"], parse_json_answer)
        report["contract_verified"] = True
    async with core.rt.sessionmaker() as session:
        assert await session.scalar(select(AiCall.id).limit(1)) is None
    save(report, "organization")
    person = await sign_up(core, "Local Draft Fixture")
    try:
        org = await new_org(core, person, "Draft Workshop", install=False)
        for product in sorted({prompt.split("/")[1] for prompt in ids} - {"kadr"}):
            installed = await core.http.put(
                f"/platform/v1/orgs/{org}/products/{product}", headers=person.auth(),
            )
            assert installed.status_code in (200, 201)
    finally:
        await person.browser.aclose()

    save(report, "registration")
    registered = {}
    for prompt in ids:
        product = prompt.split("/")[1]
        client = CLIENT.get(product, product + "-api")
        headers = {"Authorization": "Bearer " + await core.service_token(client)}
        version = await register(core, prompt, inventory[prompt], headers)
        registered[prompt] = (headers, version)

    report["registration_replays"] = len(registered)
    save(report, "registered")
    seen: set[str] = set()
    for prompt in ids:
        headers, version = registered[prompt]
        spec = inventory[prompt]
        definition = json.dumps(spec, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        examples = [("en", None), ("fa", None)] + [(case.locale, case) for case in extra]
        for locale, example in examples:
            row: Json = {
                "case": example.label if example is not None else "standard",
                "prompt": prompt, "locale": locale, "revision": version,
                "definition_sha256": sha256(definition.encode()).hexdigest(),
                "passed": False, "step": "request",
            }
            report["cases"].append(row)
            save(report, "inference")
            try:
                await attempt(core, org, prompt, locale, spec, version, headers, seen, row, example=example)
            finally:
                report["verified"] += int(row["passed"])
                for key in ("input_tokens", "output_tokens"):
                    report[key] += row.get(key, 0)
                save(report, "inference")
    if guided:
        for locale in ("en", "fa"):
            row = {"playbook": "pipeline_snapshot", "mode": "actions", "locale": locale,
                   "step": "setup", "passed": False}
            report["playbooks"].append(row)
            save(report, "guided")
            try:
                await guided_cases.pipeline(core, locale, seen, row, MODEL, PROVIDER, ENDPOINT)
            finally:
                report["verified"] += int(row["passed"])
                for key in ("input_tokens", "output_tokens"):
                    report[key] += row.get(key, 0)
                save(report, "guided")
    report["passed"] = len(seen) == report["verified"] == report["requested"]
    save(report, "complete" if report["passed"] else "incomplete")
    assert report["passed"]

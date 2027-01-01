"""Bilingual, synthetic requests for a fresh isolated Core. Export checks and counts only."""

import asyncio
import json
import re
from time import monotonic

from registry_fixtures import TRIALS
from sqlalchemy import select

from resana_core.agents import guidance, priorities
from resana_core.agents.runtime import AgentWorker
from resana_core.mcp.core_tools import CORE_TOOLS
from resana_core.models import AgentStep, AiCall
from resana_core.services import billing

REPLY = "prompts/ahanroba/reply_classifier"
EMPLOYER = "prompts/tik/match-employer-name"
PAY = "prompts/shafaf/extract-ad-salary"
KIT = "prompts/sohbat/kit.lint_fairness.v1"
LIMITS = {REPLY: 250, EMPLOYER: 60, PAY: 300, KIT: 900}
DATES = ("snooze_until", "snooze_until_jalali", "return_date", "return_date_jalali")
AGENT = "resana.hire_copilot"
PLAY = "pipeline_snapshot"
READS = ["core.hiring_overview", "core.list_products"]


def sample(prompt, locale):
    assert locale in ("en", "fa")
    if prompt == PAY:
        # The registry's salary fixture is Persian and repeats an example in the
        # prompt. Use different values to distinguish extraction from repetition.
        return {"text": "Monthly gross salary ranges from USD 3300 to USD 4100."
                if locale == "en" else "حقوق ماهانه ۳۱ تا ۳۵ میلیون تومان"}
    if locale == "en":
        return TRIALS[prompt.removeprefix("prompts/")]
    if prompt == REPLY:
        return {"text": "علاقه‌مندم. لطفاً جزئیات این موقعیت شغلی را برایم بفرستید."}
    if prompt == EMPLOYER:
        return {"a": "پخش داروی سپید", "b": "شرکت نرم افزار کوهستان"}
    assert prompt == KIT
    return {
        "role": "مهندس نرم‌افزار",
        "questions": [
            {"id": "q2", "text": "چگونه برنامه را قبل از انتشار آزمایش می‌کنید؟"},
            {"id": "q7", "text": "آیا متأهل هستید یا مجرد؟"},
        ],
    }


def checks(prompt, locale, payload, output):
    """Core has already required an exact registered schema and a complete response."""
    english = locale == "en"
    if prompt == REPLY:
        return {
            "class_matches": output["class"] == ("unsubscribe" if english else "interested"),
            "no_invented_date": all(output[k] is None for k in DATES),
        }
    if prompt == EMPLOYER:
        return {"employer_decision": output == {"match": "match" if english else "no_match"}}
    if prompt == PAY:
        return {
            "bounds": [output["min"], output["max"]] == ([3300, 4100] if english else [31_000_000, 35_000_000]),
            "unit": output["unit"] == ("usd" if english else "toman"),
            "period": output["pay_period"] == "monthly",
            "basis": output["net_or_gross"] == ("gross" if english else None),
        }
    assert prompt == KIT
    rows = output["findings"]
    finding = rows[0] if len(rows) == 1 else {}
    text = finding.get("suggestion", "").strip()
    return {
        "one_finding": len(rows) == 1,
        "correct_question": finding.get("question_id") == ("q1" if english else "q7"),
        "category": finding.get("category") == "marital_status",
        "new_suggestion": bool(text) and all(text != q["text"] for q in payload["questions"]),
    }


def review(inventory):
    """Before generation, check that schema-valid but wrong answers fail the evidence gate."""
    from jsonschema.validators import validator_for

    for prompt, cap in LIMITS.items():
        assert inventory[prompt]["params"]["max_tokens"] == cap
    reply = dict.fromkeys(DATES) | {"class": "unsubscribe", "confidence": 1}
    pay = {"min": 31_000_000, "max": 35_000_000, "unit": "toman",
           "pay_period": "monthly", "net_or_gross": None, "confidence": 1}
    item = {"question_id": "q7", "category": "marital_status", "severity": "blocking",
            "suggestion": "چگونه یک خطای نرم‌افزار را پیدا و برطرف می‌کنید؟"}
    for prompt, locale, good, bad in (
        (REPLY, "en", reply, [reply | {"class": "not_interested"}, reply | {"return_date": "2030-01-01"}]),
        (EMPLOYER, "fa", {"match": "no_match"}, [{"match": "uncertain"}, {"match": "match"}]),
        (PAY, "fa", pay, [pay | {"net_or_gross": "net"}, pay | {"min": 31}, pay | {"unit": "rial"}]),
        (KIT, "fa", {"findings": [item]}, [
            {"findings": []}, {"findings": [item | {"question_id": "q2"}]},
            {"findings": [item, item | {"question_id": "q2"}]},
        ]),
    ):
        schema = inventory[prompt]["output_schema"]
        validator = validator_for(schema)(schema)
        for output in [good, *bad]:
            assert validator.is_valid(output)
            assert all(checks(prompt, locale, sample(prompt, locale), output).values()) == (output == good)


async def pipeline(core, locale, seen, row, model, provider, endpoint):
    """Run the normal Core-only playbook. No product API availability is inferred."""
    from test_agent_runtime import _copilot_person, _run, _tool_calls

    assert locale in ("en", "fa") and len(guidance.TOPICS) == 19 and guidance.supports(AGENT, PLAY)
    definition = core.rt.ai.definitions.get(await core.rt.registry(), AGENT)
    assert definition and definition.product == definition.executor == "core"
    play = definition.playbook(PLAY)
    assert play and not play.prompt and play.inputs == ("days",)
    assert [step.tool for step in play.steps] == READS
    assert [step.arguments for step in play.steps] == [{"days": "{days}"}, {}]
    classes = {tool.spec.name: tool.spec.tool_class for tool in CORE_TOOLS}
    assert all(definition.allows_tool(name) and classes[name] == "read" for name in READS)

    # This is Core's normal signed-in owner fixture on its own private test org.
    owner = await _copilot_person(core, "Pipeline workshop " + locale)
    try:
        days = 7 if locale == "en" else 30
        worker = AgentWorker(core.rt, worker_id="pipeline-" + locale, concurrency=1)
        row.update(step="create", days=days)
        created = await core.http.post("/platform/v1/agents/runs", headers=owner.auth(), json={
            "agent": AGENT, "playbook": PLAY, "inputs": {"days": days},
            "input": {"guidance": "actions"}, "locale": locale,
        })
        assert created.status_code == 201
        rid = created.json()["id"]
        assert await worker.claim() == rid
        requests = []

        async def observe(request):
            assert request.url.host in {"127.0.0.1", "localhost"}
            if str(request.url) == endpoint + "/chat/completions":
                assert request.method == "POST" and not requests
                requests.append(json.loads(request.content))

        hooks = core.rt.ai.router._http.event_hooks["request"]
        row["step"] = "agent"
        started = monotonic()
        hooks.append(observe)
        try:
            async with asyncio.timeout(165):
                await worker.drive(rid)
        finally:
            hooks.remove(observe)
            row.update(elapsed_ms=round((monotonic() - started) * 1000), local_calls=len(requests))

        row["step"] = "reads"
        run = await _run(core, owner, rid)
        assert run["agent"] == AGENT and run["org_id"] == owner.org_id
        assert run["on_behalf_of"] == owner.user_id and not run["pending_approvals"]
        assert run["input"]["playbook"] == PLAY and run["input"]["locale"] == locale
        calls = await _tool_calls(core, rid)
        assert [c.tool for c in calls] == READS and [c.arguments for c in calls] == [{"days": days}, {}]
        assert all(c.org_id == owner.org_id and c.status == "executed" and c.tool_class == "read"
                   and not c.approval_id and not c.error for c in calls)
        facts = [{"tool": c.tool, "result": guidance.evidence(c.tool, c.result["value"])} for c in calls]
        assert facts[0]["result"] == {
            "days": days, "received": 0, "open_roles": 0, "followups": 0, "help_requested": 0,
            "expired_links": 0, "due_reviews": 0, "unassigned": 0,
        }
        assert facts[1]["result"]["returned"] > 0
        events = [s["payload"] for s in run["step_list"] if s["kind"] == "tool_result"]
        assert all(s["status"] == "ok" for s in events)
        assert [{"tool": e["tool"], "result": e["outcome"]["result"]} for e in events] == facts
        row.update(reads=len(events), step="request")
        plan = priorities.plan(PLAY, locale, "actions", facts)
        assert plan and set(plan.options) == {"verify_intake", "opening_brief", "check_scope"}
        request, = requests
        assert request["model"] == model and request["tools"] == [plan.tool()]
        assert request["messages"] == plan.messages()
        assert 0 < request["max_tokens"] <= core.rt.settings.agent_turn_limit(report=True, lookup=False)
        row.update(request_matched=True, step="result")
        assert run["status"] == "succeeded" and run["usage"]["model_calls"] == 1
        assert float(run["usage"]["cost_usd"]) == 0
        answer = run["output"]["answer"]
        assert re.search(r"[آ-ی]{3,}" if locale == "fa" else r"[A-Za-z]{3,}", answer)
        assert ("۳۰" if locale == "fa" else "Last 7 days") in answer
        row["step"] = "persistence"
        async with core.rt.sessionmaker() as session:
            persisted = (await session.scalars(select(AgentStep.payload).where(
                AgentStep.run_id == rid, AgentStep.kind == "assistant",
            ))).all()
            result, = [s for s in persisted if s.get("source") == "model"]
            chosen = result["priorities"]
            assert len(chosen) == len(set(chosen)) == 2 and set(chosen) <= plan.options.keys()
            assert result["model"] == model and result["tool_calls"] == []
            assert result["content"] == answer == plan.render(chosen)
            row.update(priorities=len(chosen), rendered=True, step="metering")
            records = (await session.scalars(select(AiCall))).all()
            call, = [c for c in records if c.id not in seen]
            assert len(records) == len(seen) + 1 and call.id == result["call_log_id"]
            assert call.run_id == rid and call.org_id == owner.org_id and call.product == "core"
            assert call.prompt_id == "agents/" + AGENT and call.operation == "agent" and call.route == "fast"
            assert call.status == "ok" and call.provider == provider and call.model == model
            assert call.cost_usd == 0 and not call.cached and not call.attempts and not call.error
            assert 0 < call.output_tokens <= request["max_tokens"] and call.input_tokens > 0 and call.latency_ms > 0
            usage = await billing.usage(session, owner.org_id, call.product, billing.period_of(call.created_at))
            assert usage["ai_requests"] == 1 and usage["ai_tokens"] == call.input_tokens + call.output_tokens
            assert usage.get("ai_cost_microusd", 0) == 0
            seen.add(call.id)
            row.update(input_tokens=call.input_tokens, output_tokens=call.output_tokens, model_ms=call.latency_ms,
                       metered=True, passed=True, step="complete")
    finally:
        await owner.browser.aclose()

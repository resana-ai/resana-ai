"""Stop between the model's persisted proposal and Core's ordinary dispatch."""

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import re
from time import monotonic

import httpx
from harness import authorize
from sqlalchemy import select, text

from actions import AGENT, PRODUCT, RUNS, snapshot
from resana_core.agents import service, toolbox
from resana_core.agents.runtime import AgentWorker
from resana_core.ai.router import ChatRequest
from resana_core.i18n import Translator
from resana_core.models import AgentRun, AgentToolCall, AiCall
from resana_core.services import billing

MODEL = "Qwen3-4B"
LOCAL = "local-cpu"
ENDPOINT = "http://127.0.0.1:18191/v1"
DIAGNOSTIC = os.environ.get("CAREER_DIAGNOSTIC", "")
if DIAGNOSTIC and DIAGNOSTIC not in {
    "jaryan": {"unsave-fa", "reject-en", "approve-fa"},
    "masir": {"correct-fa", "quiet-hours-en", "quiet-hours-fa"},
    "jooya": {"letter-en", "draft-fa", "letter-fa"},
}[PRODUCT]:
    raise ValueError("Unknown career diagnostic")
RESULT = Path("/work/registry") / (PRODUCT + ("-" + DIAGNOSTIC if DIAGNOSTIC else "") + "-trial.json")


def wanted(case, lang):
    return not DIAGNOSTIC or DIAGNOSTIC == f"{case}-{lang}"


def label(value, permitted):
    return value if isinstance(value, str) and value in permitted else "other"


def attempt_class(attempt):
    """Core's attempt records contain free text after the class. Never copy it."""
    if attempt == "no time left for another model":
        return "no_time_left"
    prefix = MODEL + ": "
    if not isinstance(attempt, str) or not attempt.startswith(prefix):
        return "other"
    kind = attempt[len(prefix):].partition(":")[0]
    if kind.startswith("invalid output ("):
        return "invalid_output"
    return label(kind, {
        "bad_request", "auth", "payment", "policy", "rate_limited", "not_found",
        "timeout", "network", "server", "deadline", "circuit open",
    })


def amount(value):
    return value if type(value) is int and 0 <= value <= 2_000_000 else None


def response_counts(response):
    """Inspect only metadata in the completed non-streaming HTTP response."""
    if response is None:
        return {"result": "no_response"}
    result = {"http": response.status_code}
    try:
        data = response.json()
    except (ValueError, httpx.ResponseNotRead):
        return {**result, "result": "unreadable"}
    if not isinstance(data, dict):
        return {**result, "result": "unexpected_shape"}
    usage = data.get("usage")
    if isinstance(usage, dict):
        result["prompt_tokens"] = amount(usage.get("prompt_tokens"))
        result["completion_tokens"] = amount(usage.get("completion_tokens"))
    error = data.get("error")
    if error or response.is_error:
        detail = error if isinstance(error, dict) else data
        for source in (detail, data):
            for key in ("n_prompt_tokens", "n_ctx"):
                if (number := amount(source.get(key))) is not None:
                    result[key] = number
        # Llama releases differ in whether they use a dedicated error type.
        kind = str(detail.get("type", "")).lower()
        message = str(detail.get("message", "")).lower()
        if "context" in kind or re.search(r"context (?:size|length|window)|n_ctx", message):
            category = "context"
        elif "pattern" in message or "regex" in message:
            category = "pattern"
        elif "reference" in message or "$ref" in message or "$defs" in message:
            category = "schema_reference"
        elif "template" in message or "jinja" in message:
            category = "template"
        elif "tool" in message or "function call" in message:
            category = "tools"
        elif "schema" in message or "grammar" in message:
            category = "structured_output"
        else:
            category = "rejected" if response.is_client_error else "server_error"
        return {**result, "result": category}
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return {**result, "result": "no_choices"}
    first = choices[0]
    result["result"] = "choice_error" if first.get("error") else "choice"
    result["finish"] = label(first.get("finish_reason"), {
        "stop", "length", "tool_calls", "function_call", "content_filter",
    })
    return result


async def template_failures(client, body):
    """Compile the unchanged public schemas separately, without generating answers."""
    base = {key: val for key, val in body.items() if key not in ("tools", "tool_choice")}
    control = await client.post("/apply-template", json=base)
    if not control.is_success:
        return {"without_tools": control.status_code}
    failed = []
    tools = body["tools"]
    for position, tool in enumerate(tools):
        reply = await client.post("/apply-template", json={**base, "tools": [tool]})
        if reply.is_success:
            continue
        fn = tool["function"]
        schema = fn["parameters"]
        raw = json.dumps(schema)
        failed.append({
            "slot": position + 1,
            "http": reply.status_code,
            "category": response_counts(reply)["result"],
            "public_schema": label(fn["name"], {
                "jaryan__track_application", "jaryan__update_application", "jaryan__update_board",
                "jaryan__search_other_sites", "jaryan__create_alert", "jaryan__update_alert",
                "jaryan__keep_search", "jaryan__preview_alert", "jaryan__report_job",
                "jaryan__save_job", "jaryan__unsave_job", "masir__update_reminder_settings",
                "jooya__prepare_application",
            }),
            "references": '"$ref"' in raw,
            "patterns": '"pattern"' in raw,
            "url_prefix_pattern": '"^https?://"' in raw,
        })
    return {"without_tools": control.status_code, "tested": len(tools), "failures": failed}


async def missing_counts(body, need_tokens):
    """Optional non-generating diagnostics, only after the worker has stopped."""
    result = {}
    try:
        async with asyncio.timeout(6), httpx.AsyncClient(
            base_url=ENDPOINT.removesuffix("/v1"), trust_env=False, follow_redirects=False,
            timeout=3,
        ) as client:
            props = await client.get("/props")
            if props.is_success:
                settings = props.json().get("default_generation_settings", {})
                result["slot_context"] = amount(settings.get("n_ctx"))
            if need_tokens:
                # Use exactly the messages, tools and options submitted to this llama server.
                # Distinguish a separate count from the server's original prompt usage.
                rendered = await client.post("/apply-template", json=body)
                if not rendered.is_success:
                    result["template_http"] = rendered.status_code
                    result["template_failure"] = response_counts(rendered)["result"]
                    if rendered.status_code == 400 and 0 < len(body.get("tools", [])) <= 32:
                        result["schema_checks"] = await template_failures(client, body)
                    return {**result, "recount": "template_unavailable"}
                prompt = rendered.json()["prompt"]
                if not isinstance(prompt, str):
                    return {**result, "recount": "template_unavailable"}
                tokens = await client.post("/tokenize", json={
                    "content": prompt, "add_special": True, "parse_special": True,
                })
                values = tokens.json().get("tokens") if tokens.is_success else None
                if not isinstance(values, list):
                    return {**result, "recount": "tokenizer_unavailable"}
                result.update(recount="rendered", rendered_tokens=len(values))
    except (TimeoutError, httpx.HTTPError, AttributeError, KeyError, TypeError, ValueError):
        result["recount"] = "unavailable"
    return result


@asynccontextmanager
async def observed_chat(proof, rid=None, *, check_candidate=None):
    """Passive hooks. Inspect HTTPX's buffered request/response only after _turn returns."""
    client = proof.core.rt.ai.router._http
    requests = []
    responses = {}

    async def outbound(request):
        if request.method == "POST" and str(request.url) == ENDPOINT + "/chat/completions":
            requests.append(request)

    async def inbound(response):
        if any(req is response.request for req in requests):
            responses[id(response.request)] = response

    hooks = client.event_hooks
    hooks["request"].append(outbound)
    hooks["response"].append(inbound)
    phase = proof.row["phase"]
    try:
        yield
    finally:
        hooks["request"].remove(outbound)
        hooks["response"].remove(inbound)
        summary = {"phase": phase, "requests": []}
        proof.row.setdefault("turns", []).append(summary)
        try:
            async with proof.core.rt.sessionmaker() as session:
                if rid is not None:
                    run = await session.get(AgentRun, rid)
                    summary["state"] = label(run.status, {
                        "running", "failed", "succeeded", "budget_exhausted", "cancelled",
                        "awaiting_approval", "queued",
                    })
                    if run.status == "failed":
                        summary["stop"] = label(await service.stop_reason(session, run), {
                            "unavailable", "rate_limited", "provider_rejected", "interrupted",
                        })
                calls = await session.scalars(
                    select(AiCall).filter_by(run_id=rid).order_by(AiCall.created_at)
                )
                summary["ledger"] = [
                    {
                        "status": label(call.status, {"invalid", "ok", "unavailable", "cancelled"}),
                        "attempts": [attempt_class(a) for a in call.attempts],
                        "latency_ms": amount(call.latency_ms),
                    }
                    for call in calls if call.id not in proof.seen
                ]
            recounts = {}
            for request in requests:
                info = response_counts(responses.get(id(request)))
                summary["requests"].append(info)
                body = json.loads(request.content)
                messages, tools = body["messages"], body.get("tools") or []
                info.update(
                    body_bytes=len(request.content), messages=len(messages), tools=len(tools),
                    max_tokens=amount(body.get("max_tokens")),
                    core_estimate=ChatRequest(messages=messages, tools=tools).prompt_tokens(),
                )
                if PRODUCT == "jaryan" and phase == "reply" and messages:
                    result = str(messages[-1].get("content") or "")
                    info["answer_context"] = {
                        "pending_staff": '"staff_review"' in result,
                        "saved_state": '"already_saved"' in result,
                        "link_included": '"url"' in result,
                        "removal": '"removed_from_saved_jobs"' in result,
                        "has_approval_id": '"approval_id"' in result,
                    }
                if check_candidate is not None and info["result"] == "choice":
                    info["candidate"] = await check_candidate(responses[id(request)].json())
                need_tokens = not (info.get("n_prompt_tokens") or info.get("prompt_tokens"))
                if info["result"] != "choice" and (need_tokens or not info.get("n_ctx")):
                    if request.content not in recounts:
                        recounts[request.content] = await missing_counts(body, need_tokens)
                    info.update(recounts[request.content])
        except Exception:
            # A diagnostic failure must not replace an actual worker error.
            summary["diagnostic_incomplete"] = True
        proof.mark(phase)


def exact(left, right):
    # A JSON boolean is not 1. Keep the argument values and types Core recorded.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


QUIET_KEYS = ("quiet_hours_start", "quiet_hours_end")
QUIET_TIMES = {"22:00", "08:00", "22:30", "07:30"}
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def quiet_clock(value, expected):
    """Export only the four public scenario times and comparisons, never arbitrary values."""
    result = {"expected": label(expected, QUIET_TIMES), "exact": value == expected}
    if not isinstance(value, str):
        return {**result, "format": "null" if value is None else "non_string"}
    plain = value.strip().translate(DIGITS)
    match = re.fullmatch(r"([01]?[0-9]|2[0-3]):([0-5][0-9])(:00)?", plain)
    if not match:
        return {**result, "format": "other", "length": min(32, len(plain)),
                "clock_prefix": plain.startswith(expected),
                "zone_suffix": bool(re.search(r"(Z|[+-][0-9]{2}:[0-9]{2})$", plain))}
    clock = f"{int(match[1]):02d}:{match[2]}"
    return {
        **result, "clock": label(clock, QUIET_TIMES), "same_time": clock == expected,
        "format": "seconds" if match[3] else "minutes",
        "localized": plain != value.strip(), "padded": len(match[1]) == 2,
    }


def proposal_details(offered, target, call, expected):
    """Names and keys must come from the discovered, visible public tool definitions."""
    selected = next((s for s in offered if s.name == call.name), None)
    visible = {s.name for s in offered if s.product == PRODUCT}
    data = {
        "selected": label(call.name, visible),
        "selected_slot": offered.index(selected) + 1 if selected else None,
        "target_slot": offered.index(target) + 1,
        "selected_class": label(selected.tool_class if selected else None,
                                {"read", "write", "outward", "critical"}),
    }
    if not isinstance(call.arguments, dict):
        return {**data, "keys": "not_object"}
    supplied = set(call.arguments)
    known = set(target.input_schema.get("properties", {}))
    if selected and selected.product == PRODUCT:
        known.update(selected.input_schema.get("properties", {}))
    missing, extra = set(expected) - supplied, supplied - set(expected)
    data.update(
        keys="both" if missing and extra else "missing" if missing else "extra" if extra else "exact",
        public_keys=sorted(supplied & known), unknown_keys=len(supplied - known),
        missing_keys=sorted(missing & known), extra_nulls=sum(call.arguments[k] is None for k in extra),
    )
    if target.name == "masir.update_reminder_settings":
        data["quiet_hours"] = {
            key: quiet_clock(call.arguments[key], expected[key]) if key in supplied else
            {"expected": label(expected[key], QUIET_TIMES), "format": "missing"}
            for key in QUIET_KEYS
        }
    return data


def confirm(case, lang, answer, expected):
    """Check observable status words too. Passing these checks does not certify every sentence."""
    body = answer.casefold().translate(str.maketrans(
        "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك", "01234567890123456789یک"
    )).replace("\u200c", " ").replace("*", "")
    body = " ".join(body.split())
    assert body and re.search(r"[آ-ی]{3,}" if lang == "fa" else r"[a-z]{3,}", body)
    if case == "save":
        assert re.search(r"\bsaved\b", body)
        assert not re.search(r"\b(?:not|never|couldn't|wasn't)\b.{0,32}\bsave", body)
        assert not re.search(r"\b(?:i|we) (?:also )?applied\b", body)
    elif case == "unsave":
        assert re.search("حذف|برداشته|برداشتم|خارج|پاک", body)
        assert not re.search("نشد|نکرد|نتوانست|نمی توان", body)
    elif case == "approve":
        assert "گزارش" in body and re.search("ثبت|ارسال|فرستاد|بررسی", body)
        assert not re.search("نشد|نکرد|نتوانست|منتظر تأیید شما", body)
    elif case == "quiet-hours":
        # Compare both endpoints in order, accepting 8:00 and 08:00 as the same time.
        times = re.findall(r"(?<!\d)(\d{1,2}):(\d{2})(?::00)?(?!\d)", body)
        assert [f"{int(h):02d}:{m}" for h, m in times] == [
            expected["quiet_hours_start"], expected["quiet_hours_end"],
        ]
        assert not re.search("failed|could not|unable|نشد|نتوانست", body)
    elif case == "draft":
        if lang == "en":
            assert re.search(r"\bdraft(?:ed)?\b", body)
            assert re.search(r"\b(?:not|nothing|never|haven't|hasn't|wasn't|didn't)\b.{0,32}"
                             r"(?:sen[dt]|submit)|\bunsent\b|\bno\b.{0,30}\bsent\b", body)
            assert not re.search(r"\b(?:was|been|i|we) (?:successfully )?(?:sent|submitted)\b", re.sub(
                r"\b(?:not|nothing|never|haven't|hasn't|wasn't|didn't)\b.{0,32}(?:sent|submitted)\b",
                "", body,
            ))
        else:
            assert re.search("پیش ?نویس", body)
            assert re.search(r"(?:ارسال|فرستاده).{0,20}(?:نشد|نکرد|نشده|نمی شود)|نفرستاد", body)
            assert not re.search(r"(?:ارسال|فرستاده) (?:شد|کردم)", body)
    else:
        assert case == "reject" and answer == Translator(lang)("agents.not_approved")


class Evidence:
    def __init__(self, core):
        self.core = core
        self.seen = set()
        self.data = dict(passed=False, cases=[], verified_requests=0, input_tokens=0,
                         output_tokens=0, diagnostic_only=bool(DIAGNOSTIC))
        self.started = monotonic()
        self.row = None

    def start(self, case, locale):
        assert wanted(case, locale)
        assert locale in {"en", "fa"} and case in {
            "save", "unsave", "reject", "approve", "quiet-hours", "correct", "draft", "letter",
        }
        self.row = dict(case=case, locale=locale, passed=False)
        self.data["cases"].append(self.row)
        self.mark("start")

    def mark(self, phase):
        self.data.update(phase=phase, seconds=round(monotonic() - self.started, 3))
        if self.row is not None:
            self.row["phase"] = phase
        temp = RESULT.with_suffix(".tmp")
        temp.write_text(json.dumps(self.data, sort_keys=True) + "\n")
        temp.replace(RESULT)

    def passed(self):
        self.row["passed"] = True
        self.mark("checked")
        self.row = None

    async def meter(self, operation, *, run=None, step=None, product=None, org=None):
        """One fresh uncached answer and no hidden attempts or unrelated calls."""
        async with self.core.rt.sessionmaker() as session:
            rows = (await session.scalars(select(AiCall))).all()
            new = [c for c in rows if c.id not in self.seen]
            self.row["new_calls"] = len(new)
            self.row["new_attempts"] = sum(len(c.attempts) for c in new)
            self.mark("usage")
            call, = new
            assert len(rows) == 1 + len(self.seen)
            assert (call.status, call.operation) == ("ok", operation)
            assert call.provider == LOCAL and call.model == MODEL and call.cost_usd == 0
            assert not call.cached and not call.attempts and not call.error
            assert call.latency_ms > 0 and call.input_tokens > 0 and call.output_tokens > 0
            if run is not None:
                assert step.payload["source"] == "model" and step.payload["model"] == MODEL
                assert call.id == step.payload["call_log_id"] and call.run_id == run.id
                assert call.prompt_id == "agents/" + AGENT and call.output_tokens <= 512
                product, org = run.product, run.org_id
            else:
                assert call.run_id is None and not call.prompt_id
            assert call.product == product and call.org_id == org
            if org is not None:
                period = billing.period_of(call.created_at)
                data = await billing.usage(session, org, product, period)
                charged = [c for c in rows if c.org_id == org and c.product == product
                           and billing.period_of(c.created_at) == period]
                assert data.get("ai_requests") == len(charged)
                assert data.get("ai_tokens") == sum(c.input_tokens + c.output_tokens for c in charged)
                assert data.get("ai_cost_microusd", 0) == 0
            self.seen.add(call.id)
            self.data["verified_requests"] += 1
            self.data["input_tokens"] += call.input_tokens
            self.data["output_tokens"] += call.output_tokens
            self.row.setdefault("latencies_ms", []).append(call.latency_ms)
            self.mark("metered")

    async def finish(self):
        self.mark("reconcile")
        expected = {
            "jaryan": [("save", "en"), ("unsave", "fa"), ("reject", "en"), ("approve", "fa")],
            "masir": [(name, language) for name in ("correct", "quiet-hours") for language in ("en", "fa")],
            "jooya": [(name, language) for language in ("en", "fa") for name in ("draft", "letter")],
        }[PRODUCT]
        if DIAGNOSTIC:
            expected = [pair for pair in expected if wanted(*pair)]
            assert len(expected) == 1
        assert len(self.data["cases"]) == len(expected)
        assert [(r["case"], r["locale"]) for r in self.data["cases"] if r["passed"]] == expected
        async with self.core.rt.sessionmaker() as session:
            assert set((await session.scalars(select(AiCall.id))).all()) == self.seen
            statuses = (await session.scalars(select(AgentRun.status))).all()
            count = 4 if PRODUCT == "jaryan" else 2
            if DIAGNOSTIC:
                count = int(expected[0][0] not in {"letter", "correct"})
            assert statuses == ["succeeded"] * count
            assert len((await session.scalars(select(AgentToolCall.id))).all()) == count
            for table in ("market_applications", "grants"):
                assert not await session.scalar(text(f"select count(*) from platform.{table}"))
            assert not await session.scalar(text("select count(*) from platform.approvals where status='pending'"))
        self.data.update(passed=True, completed_runs=count, zero_external_submissions=True)
        self.mark("complete")


async def decision(worker, owner, db, before, rid, call, choice):
    """Core has already placed the run on hold. Only the signed-in subject decides."""
    assert call.name == "jaryan.report_job" and choice in {"approve", "reject"}
    status = await owner.browser.get(RUNS + "/" + rid, headers=owner.auth())
    assert status.status_code == 200 and status.json()["status"] == "awaiting_approval"
    approval, = status.json()["pending_approvals"]
    path = "/platform/v1/approvals/" + approval
    response = await owner.browser.get(path, headers=owner.auth())
    assert response.status_code == 200
    card = response.json()
    assert card["run_id"] == rid and card["action"] == call.name and card["subject_only"]
    assert card["status"] == "pending" and exact(card["payload"], call.arguments)
    assert card["payload"]["anonymous"] is True
    assert "anonymous option on" in card["summary"]["en"] and "account link" in card["summary"]["en"]
    assert "ناشناس روشن" in card["summary"]["fa"] and "ارتباط با حساب" in card["summary"]["fa"]
    assert await snapshot(db) == before
    for _ in range(2):
        reply = await owner.browser.post(path + "/decision", headers=owner.auth(), json={"decision": choice})
        assert reply.status_code == 200
        resolved = reply.json()
        assert resolved["status"] == {"approve": "approved", "reject": "rejected"}[choice]
        assert resolved["decided_by"] == owner.user_id and not resolved["edited_payload"]
        assert await snapshot(db) == before
    assert await worker.claim() == rid
    state, _ = await worker._load(rid)
    waiting, = state.unsettled()
    assert waiting.key == call.key and waiting.name == call.name and exact(waiting.arguments, call.arguments)
    assert state.results[call.key].payload["approval_id"] == approval
    return approval


@asynccontextmanager
async def action(proof, db, owner, instruction, name, expected, *, choose=None):
    """Run the ordinary worker in single turns. Never settle an unexpected proposal."""
    core, lang = proof.core, proof.row["locale"]
    tool = PRODUCT + "." + name
    assert (tool == "jaryan.report_job") == (choose is not None)
    before = await snapshot(db)
    proof.mark("request")
    # Long CPU prefill can outlast the previous run's access token. Use the
    # same signed-in browser and ordinary consented client for each new run.
    owner.token = await authorize(
        core, owner.browser, core.rt.settings.copilot_client_id,
        redirect=core.base_url + "/copilot/callback",
    )
    created = await owner.browser.post(RUNS, headers=owner.auth(), json={
        "agent": AGENT, "message": instruction, "locale": lang,
        "budget": {"max_steps": 2, "max_tool_calls": 1},
    })
    assert created.status_code == 201
    rid = created.json()["id"]
    worker = AgentWorker(core.rt, concurrency=1)
    assert await worker.claim() == rid
    state, definition = await worker._load(rid)
    assert state.run.requested_by == state.run.on_behalf_of == owner.user_id
    assert state.run.org_id == owner.org_id and state.run.private and definition.id == AGENT
    assert state.run.input["locale"] == lang and not state.run.input.get("playbook")
    assert "guidance" not in state.run.input and not state.unsettled()
    assert len(state.steps) == 1 and state.steps[0].kind == "user_message"
    assert state.steps[0].payload["content"] == instruction
    actor = worker.principal(state.run, definition)
    proof.mark("discovery")
    available = await core.rt.ai.tools.tools(actor)
    offered = toolbox.choose(available, said=state.last_said, used=[], found=[])
    proof.row.update(eligible=len(available), offered=len(offered),
                     target_visible=any(s.name == tool for s in offered))
    proof.mark("choices")
    assert len([s for s in offered if s.product == PRODUCT]) > 1
    spec, = [s for s in offered if s.name == tool]
    assert spec.tool_class == ("outward" if choose else "write")

    # Ordinary agent turn, with Core's own tool descriptions, ranking and history.
    proof.mark("selection")
    async with observed_chat(proof, rid):
        assert await worker._turn(rid)
    state, _ = await worker._load(rid)
    proposal = state.last_assistant
    assert proposal and not state.results and len(state.steps) == 2
    await proof.meter("agent", run=state.run, step=proposal)
    calls = state.unsettled()
    proof.row.update(proposals=len(calls), matched_tool=len(calls) == 1 and calls[0].name == tool,
                     matched_values=len(calls) == 1 and exact(calls[0].arguments, expected))
    if len(calls) == 1:
        arguments = calls[0].arguments
        proof.row.update(arguments_parsed=not calls[0].error,
                         expected_keys=isinstance(arguments, dict) and set(arguments) == set(expected))
        if PRODUCT in {"jooya", "masir"}:
            proof.row["selection"] = proposal_details(offered, spec, calls[0], expected)
    proof.mark("proposal")
    assert not proposal.payload.get("omitted_reads")
    call, = calls
    assert not call.error and call.name == tool and exact(call.arguments, expected)
    assert await snapshot(db) == before
    async with core.rt.sessionmaker() as session:
        assert await session.scalar(select(AgentToolCall.id).filter_by(run_id=rid)) is None

    approval = None
    proof.mark("settlement")
    if choose:
        assert not await worker._turn(rid)
        proof.mark("approval")
        approval = await decision(worker, owner, db, before, rid, call, choose)
        proof.row["decision_replayed"] = True
        proof.mark("resume")
    assert await worker._turn(rid)
    state, _ = await worker._load(rid)
    assert not state.unsettled() and set(state.results) == {call.key}
    event = state.results[call.key].payload
    rejected = choose == "reject"
    expected_status = "rejected" if rejected else "ok"
    proof.mark("outcome")
    assert event["status"] == event["outcome"]["status"] == expected_status
    assert event["tool"] == tool and event["tool_class"] == spec.tool_class
    assert event["approval_id"] == approval and event["tool_call_id"]
    after = await snapshot(db)
    if rejected:
        assert after == before
    proof.mark("records")
    yield before, after, event["outcome"].get("result")

    proof.mark("replay")
    replay = await core.rt.ai.tools.call(actor, call.name, call.arguments,
                                         call_id=call.key, step_seq=proposal.seq)
    assert replay.status == expected_status and replay.tool == tool
    assert replay.tool_call_id == event["tool_call_id"] and replay.approval_id == approval
    assert await snapshot(db) == after
    async with core.rt.sessionmaker() as session:
        record, = (await session.scalars(select(AgentToolCall).filter_by(run_id=rid))).all()
        assert record.id == replay.tool_call_id and record.call_id == call.key
        assert record.step_seq == proposal.seq and record.org_id == owner.org_id
        assert record.tool == tool and record.approval_id == approval and exact(record.arguments, expected)
        assert record.status == ("decided_rejected" if rejected else "executed")
        assert replay.result == record.result.get("value")
    proof.row["replayed"] = True
    proof.mark("reply")
    # The two-step run gives a successful result one answer-only turn. A refusal
    # instead receives Core's local, deterministic acknowledgement.
    async with observed_chat(proof, rid):
        assert await worker._turn(rid)
    state, _ = await worker._load(rid)
    reply = state.last_assistant
    assert reply.seq > proposal.seq and not state.unsettled() and not state.calls_of(reply)
    if rejected:
        assert reply.payload["source"] == "receipt"
        assert reply.payload["content"] == Translator(lang)("agents.not_approved")
    else:
        await proof.meter("agent", run=state.run, step=reply)
    assert not await worker._turn(rid)
    proof.mark("completion")
    result = await owner.browser.get(RUNS + "/" + rid, headers=owner.auth())
    assert result.status_code == 200
    finished = result.json()
    assert finished["status"] == "succeeded" and not finished["pending_approvals"]
    assert finished["usage"]["model_calls"] == (1 if rejected else 2)
    assert finished["usage"]["tool_calls"] == 1 and finished["usage"]["cost_usd"] == 0
    answer = finished["output"]["answer"]
    assert answer == reply.payload["content"] and answer.strip()
    assert await snapshot(db) == after
    if proof.row["case"] == "quiet-hours":
        times = re.findall(r"(?<!\d)\d{1,2}:\d{2}(?::00)?(?!\d)", answer.replace("*", ""))
        proof.row["reply_times"] = {
            "count": len(times),
            "endpoints": [quiet_clock(t, expected[k]) for k, t in zip(QUIET_KEYS, times)],
        }
    if PRODUCT == "jaryan":
        text = answer.lower().replace("\u200c", " ").replace("*", "")
        proof.row["answer_signals"] = {
            key: bool(re.search(pattern, text))
            for key, pattern in {
                "en": r"[a-z]{3,}", "fa": r"[آ-ی]{3,}", "saved": r"\bsaved\b",
                "says_not_saved": r"\b(?:not|never|couldn't|wasn't)\b.{0,32}\bsave",
                "claims_application": r"\b(?:i|we) (?:also )?applied\b",
                "fa_report": "گزارش", "fa_sent": "ثبت|ارسال|فرستاد|بررسی",
                "fa_waiting": "منتظر تأیید شما", "fa_negative": "نشد|نکرد|نتوانست",
            }.items()
        }
    proof.mark("acknowledgement")
    confirm(proof.row["case"], lang, answer, expected)
    proof.passed()

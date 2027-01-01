"""Stop between the model's persisted proposal and Core's ordinary dispatch."""

from contextlib import asynccontextmanager
import json
from pathlib import Path
import re
from time import monotonic

from sqlalchemy import select, text

from actions import AGENT, PRODUCT, RUNS, snapshot
from resana_core.agents import toolbox
from resana_core.agents.runtime import AgentWorker
from resana_core.i18n import Translator
from resana_core.models import AgentRun, AgentToolCall, AiCall
from resana_core.services import billing

MODEL = "Qwen3-4B"
LOCAL = "local-cpu"
ENDPOINT = "http://127.0.0.1:18191/v1"
RESULT = Path("/work/registry") / (PRODUCT + "-trial.json")


def exact(left, right):
    # A JSON boolean is not 1. Keep the argument values and types Core recorded.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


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
        self.data = dict(passed=False, cases=[], verified_requests=0, input_tokens=0, output_tokens=0)
        self.started = monotonic()
        self.row = None

    def start(self, case, locale):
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
        assert [(r["case"], r["locale"]) for r in self.data["cases"] if r["passed"]] == expected
        async with self.core.rt.sessionmaker() as session:
            assert set((await session.scalars(select(AiCall.id))).all()) == self.seen
            statuses = (await session.scalars(select(AgentRun.status))).all()
            count = 4 if PRODUCT == "jaryan" else 2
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
    assert await worker._turn(rid)
    state, _ = await worker._load(rid)
    proposal = state.last_assistant
    assert proposal and not state.results and len(state.steps) == 2
    await proof.meter("agent", run=state.run, step=proposal)
    calls = state.unsettled()
    proof.row.update(proposals=len(calls), matched_tool=len(calls) == 1 and calls[0].name == tool,
                     matched_values=len(calls) == 1 and exact(calls[0].arguments, expected))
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
    proof.mark("acknowledgement")
    confirm(proof.row["case"], lang, answer, expected)
    proof.passed()

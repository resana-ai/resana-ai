"""Drive explicit tool calls without asking a model to choose or phrase them."""

import os

import asyncpg
from sqlalchemy import select

from resana_core.agents import receipts
from resana_core.agents.runtime import AgentWorker, outcome_view
from resana_core.models import AgentRun, AgentToolCall
from progress import failure

PRODUCT = os.environ["CAREER_PRODUCT"]
AGENT = "resana.talent_copilot"
RUNS = "/platform/v1/agents/runs"

# Only business records, excluding counters and internal request telemetry.
TABLES = {
    "jaryan": (
        "saved_jobs", "tracker_items", "tracker_activities", "job_reports", "review_items",
        "alerts", "reminders", "follow_ups",
    ),
    "masir": (
        "api.library_items", "api.nudge_settings", "api.goals", "api.weekly_plans",
        "api.weekly_tasks", "api.study_groups", "api.study_group_topics", "api.user_notifications",
    ),
    "jooya": (
        "seekers", "opportunities", "application_packages", "application_submissions",
        "approval_cards", "action_ledger", "user_facts", "seeker_rules", "hunt_criteria",
    ),
}


async def snapshot(db):
    rows = {}
    # Every Jooya table above has a UUID primary key. Its second column can
    # be plain JSON (hunt_criteria.target_roles), which PostgreSQL cannot sort.
    order = "id" if PRODUCT == "jooya" else "1, 2"
    for table in TABLES[PRODUCT]:
        try:
            rows[table.split(".")[-1]] = await db.fetch(f"select * from {table} order by {order}")
        except asyncpg.PostgresError as exc:
            failure({
                "42883": "snapshot-order", "42P01": "snapshot-schema", "42703": "snapshot-schema",
            }.get(exc.sqlstate, "snapshot-database"))
            raise
    if PRODUCT == "jooya":
        for row in rows["application_submissions"]:
            assert row["channel"] == "assisted"
            assert not any(row[k] for k in (
                "recipient", "external_id", "submitted_at", "approved_at", "grant_id",
            ))
        assert all(entry["action_type"] != "submission_dispatched" for entry in rows["action_ledger"])
    return rows


def changed(previous, current, *tables):
    assert {name for name in previous if current[name] != previous[name]} == set(tables)


async def decide(worker, user, run_id, request, tool, args, decision, db, original):
    """Acknowledge the exact pending report twice. Only the worker may execute it."""
    assert tool == "jaryan.report_job" and decision in ("approve", "reject")
    assert request.status == "pending_approval" and request.approval_id
    assert not await worker._await_approval(run_id, request)
    url = "/platform/v1/approvals/" + request.approval_id
    pending = await user.browser.get(url, headers=user.auth())
    assert pending.status_code == 200
    card = pending.json()
    assert card["subject_only"] and card["run_id"] == run_id and card["action"] == tool
    assert card["status"] == "pending" and card["payload"] == args
    assert card["payload"]["anonymous"] is True
    assert "anonymous option on" in card["summary"]["en"] and "account link" in card["summary"]["en"]
    assert "ناشناس روشن" in card["summary"]["fa"] and "ارتباط با حساب" in card["summary"]["fa"]
    assert await snapshot(db) == original
    for _ in range(2):
        answer = await user.browser.post(url + "/decision", headers=user.auth(), json={"decision": decision})
        assert answer.status_code == 200
        final = answer.json()
        assert final["status"] == ("approved" if decision == "approve" else "rejected")
        assert final["decided_by"] == user.user_id and not final["edited_payload"]
        assert await snapshot(db) == original
    assert await worker.claim() == run_id


async def action(core, db, user, lang, instruction, name, args, *, decision=None, lookup=None):
    """One fixed action, optionally preceded by its read. Replay each call in the same run."""
    assert not core.rt.ai.router.configured
    tool = PRODUCT + "." + name
    step = 1 if lookup is None else 2
    if lookup is not None:
        # The report approval exercise keeps its original single-action path.
        assert decision is None
        read_name, query, validate = lookup
        assert (PRODUCT, read_name, name) in {
            ("jaryan", "list_saved_jobs", "list_tracked_applications"),
            ("masir", "get_reminder_settings", "update_reminder_settings"),
            ("jooya", "list_jooya_opportunities", "dismiss_opportunity"),
            ("jooya", "list_jooya_opportunities", "save_opportunity"),
        }
        read_tool = PRODUCT + "." + read_name
    before = await snapshot(db)
    created = await user.browser.post(RUNS, headers=user.auth(), json={
        "agent": AGENT, "message": instruction, "locale": lang,
        "budget": {"max_steps": 5, "max_tool_calls": step},
    })
    assert created.status_code == 201
    rid = created.json()["id"]
    worker = AgentWorker(core.rt, concurrency=1)
    assert await worker.claim() == rid
    state, definition = await worker._load(rid)
    assert state.run.requested_by == state.run.on_behalf_of == user.user_id
    assert state.run.org_id == user.org_id and state.run.private
    assert state.run.input["locale"] == lang and definition.id == AGENT
    actor = worker.principal(state.run, definition)
    specs = await core.rt.ai.tools.tools(actor)
    spec, = [entry for entry in specs if entry.product == PRODUCT and entry.name == tool]
    assert spec.tool_class == (await core.rt.registry()).products[PRODUCT].tools[name]

    def view(seq, result):
        return receipts.conversation_step(
            outcome_view(f"{seq}:0", result, worker.settings.agents_tool_result_chars)
        )

    if lookup is not None:
        reader, = [entry for entry in specs if entry.product == PRODUCT and entry.name == read_tool]
        assert reader.tool_class == (await core.rt.registry()).products[PRODUCT].tools[read_name] == "read"
        assert spec.tool_class == ("read" if PRODUCT == "jaryan" else "write")
        first = await core.rt.ai.tools.call(actor, read_tool, query, call_id="1:0", step_seq=1)
        assert first.tool == read_tool and first.status == "ok" and first.tool_call_id and not first.approval_id
        assert await snapshot(db) == before
        repeated = await core.rt.ai.tools.call(actor, read_tool, query, call_id="1:0", step_seq=1)
        assert repeated.status == "ok" and repeated.tool_call_id == first.tool_call_id
        assert repeated.result == first.result and await snapshot(db) == before
        prior = view(1, first)
        # Validate the lookup before the second call, especially before any write.
        validate(state, prior)

    async def dispatch():
        result = await core.rt.ai.tools.call(actor, tool, args, call_id=f"{step}:0", step_seq=step)
        assert result.tool == tool and result.tool_call_id
        return result

    result = await dispatch()
    if decision:
        await decide(worker, user, rid, result, tool, args, decision, db, before)
        result = await dispatch()
    if result.status != ("rejected" if decision == "reject" else "ok"):
        failure({
            "denied": "tool-denied", "error": "tool-error",
            "pending_approval": "tool-pending", "rejected": "tool-rejected",
        }.get(result.status, "tool-unexpected"))
        raise AssertionError("unexpected tool outcome")
    after = await snapshot(db)
    if decision == "reject" or spec.tool_class == "read":
        assert after == before
    replay = await dispatch()
    assert (replay.status, replay.result) == (result.status, result.result)
    if lookup is not None:
        assert replay.tool_call_id == result.tool_call_id
    assert await snapshot(db) == after

    # This is a controlled dispatch, not a successful conversation. Explicitly
    # close the turn and consume only a cancellation owned by this worker.
    path = RUNS + "/" + rid
    cancelled = await user.browser.post(path + "/cancel", headers=user.auth())
    assert cancelled.status_code == 200
    async with core.rt.sessionmaker() as session:
        run = await session.get(AgentRun, rid)
        if run.status == "running":
            assert run.cancel_requested and run.lease_owner == worker.id
            await worker.drive(rid)
        calls = (await session.scalars(
            select(AgentToolCall).filter_by(run_id=rid).order_by(AgentToolCall.step_seq)
        )).all()
        assert len(calls) == step
        if lookup is not None:
            read, call = calls
            assert read.tool == read_tool and read.arguments == query and read.org_id == user.org_id
            assert read.status == "executed" and not read.approval_id and not call.approval_id
            assert call.arguments == args and call.tool_class == spec.tool_class
        else:
            call, = calls
        assert call.tool == tool and call.org_id == user.org_id
        assert call.status == ("decided_rejected" if decision == "reject" else "executed")
    record = await user.browser.get(path, headers=user.auth())
    assert record.status_code == 200 and record.json()["status"] == "cancelled"
    assert record.json()["usage"]["model_calls"] == 0
    if lookup is not None:
        assert record.json()["usage"]["tool_calls"] == 2
        return prior, view(2, result)
    return result.result

"""Drive explicit tool calls without asking a model to choose or phrase them."""

import os

import asyncpg
from sqlalchemy import select

from resana_core.agents.runtime import AgentWorker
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
        "api.weekly_tasks", "api.study_groups", "api.study_group_topics",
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


async def action(core, db, user, lang, instruction, name, args, *, decision=None):
    """One signed request, one fixed action, one replay and no free-text model turn."""
    assert not core.rt.ai.router.configured
    tool = PRODUCT + "." + name
    before = await snapshot(db)
    created = await user.browser.post(RUNS, headers=user.auth(), json={
        "agent": AGENT, "message": instruction, "locale": lang,
        "budget": {"max_steps": 5, "max_tool_calls": 1},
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

    async def dispatch():
        result = await core.rt.ai.tools.call(actor, tool, args, call_id="1:0", step_seq=1)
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
        call = (await session.scalars(select(AgentToolCall).filter_by(run_id=rid))).one()
        assert call.tool == tool and call.org_id == user.org_id
        assert call.status == ("decided_rejected" if decision == "reject" else "executed")
    record = await user.browser.get(path, headers=user.auth())
    assert record.status_code == 200 and record.json()["status"] == "cancelled"
    assert record.json()["usage"]["model_calls"] == 0
    return result.result

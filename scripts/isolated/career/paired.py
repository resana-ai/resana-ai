"""Synthetic first questions and signed, deliberately paired product actions."""

from datetime import datetime, time

import httpx
from harness import authorize
from sqlalchemy import select

from resana_core.agents import clarification, jaryan_receipts, receipts
from resana_core.agents.runtime import AgentWorker
from resana_core.models import AgentToolCall

from actions import AGENT, PRODUCT, RUNS, action, changed, snapshot
from progress import mark


async def clarify(core, db, owner):
    """Run only Core's local first-question path, even though personal records exist."""
    cases = {
        "jaryan": (
            ("en", "Please find me work.", "job_search", ("role", "remote")),
            ("fa", "برایم شغل پیدا کن.", "job_search", ("عنوان شغلی", "دورکاری")),
        ),
        "jooya": (
            ("en", "Find me a good job.", "job_search", ("role", "remote")),
            ("fa", "یک کار خوب برایم جور کن.", "job_search", ("عنوان شغلی", "دورکاری")),
        ),
        "masir": (
            ("en", "Fix my learning plan.", "learning", ("skill", "each week")),
            ("fa", "مسیرم را درست کن.", "learning", ("مهارت", "هر هفته")),
        ),
    }
    for lang, message, topic, hints in cases[PRODUCT]:
        mark("clarification", locale=lang)
        assert not core.rt.ai.router.configured
        assert clarification.first_question(AGENT, message) == f"agents.{topic}_details"
        before = await snapshot(db)
        created = await owner.browser.post(RUNS, headers=owner.auth(), json={
            "agent": AGENT, "message": message, "locale": lang,
        })
        assert created.status_code == 201
        rid = created.json()["id"]
        worker = AgentWorker(core.rt, concurrency=1)
        assert await worker.claim() == rid
        state, definition = await worker._load(rid)
        assert state.run.private and definition.id == AGENT
        assert not state.run.input.get("playbook") and "guidance" not in state.run.input
        assert state.run.requested_by == state.run.on_behalf_of == owner.user_id
        assert state.run.org_id == owner.org_id and state.run.input["locale"] == lang
        step, = state.steps
        assert step.kind == "user_message" and step.payload["content"] == message
        await worker.drive(rid)
        path = RUNS + "/" + rid
        reply = await owner.browser.get(path, headers=owner.auth())
        steps = await owner.browser.get(path + "/steps", headers=owner.auth())
        assert reply.status_code == steps.status_code == 200
        data = reply.json()
        assert data["status"] == "succeeded" and not data["pending_approvals"]
        assert data["usage"]["model_calls"] == data["usage"]["tool_calls"] == 0
        answer, = [s["payload"] for s in steps.json()["items"] if s["kind"] == "assistant"]
        assert answer["source"] == "clarification" and answer["details"] == topic
        assert answer["tool_calls"] == [] and answer["content"] == data["output"]["answer"]
        assert all(hint in answer["content"] for hint in hints)
        async with core.rt.sessionmaker() as session:
            assert await session.scalar(select(AgentToolCall.id).filter_by(run_id=rid)) is None
        assert await snapshot(db) == before
        mark("clarification", locale=lang, passed="clarification")


def result(view):
    """Use the same bounded step as Core's receipt formatters."""
    output = view["outcome"]
    assert view["status"] == output["status"] == "ok"
    assert not any(part.get(key) for part in (view, output, output["result"]) for key in ("cut", "truncated"))
    return output["result"]


def only(previous, current, **fields):
    """A save may update the timestamp. Every other unrequested column must match."""
    assert fields.keys() <= set(previous.keys())
    assert all(previous[k] != current[k] for k in fields)
    assert dict(current) == {**previous, **fields, "updated_at": current["updated_at"]}


async def mixed_tracker(core, db, owner, expected):
    """An extra request for tracking dates must survive the saved-titles shortcut."""
    saved = "jaryan.list_saved_jobs"
    tracked = "jaryan.list_tracked_applications"
    query = {"status": "open"}

    def check(state, read):
        turn, = [s.payload for s in state.steps if s.kind == "user_message"]
        calls = [{"name": saved, "arguments": query}, {"name": tracked, "arguments": {}}]
        kept = jaryan_receipts.scope_reads(state.run, turn, calls, {saved, tracked})
        assert [call["name"] for call in kept] == [saved, tracked]
        assert jaryan_receipts.answer(state.run, turn, query, read) is None
        jobs = result(read)
        assert jobs["total"] == len(jobs["items"]) == 2
        assert {job["job_id"] for job in jobs["items"]} == {expected["first"], expected["second"]}
        assert all(job["status"] == "open" for job in jobs["items"])
        assert len({job["employer"] for job in jobs["items"]}) == 1

    for lang, message in (
        ("en", "List the titles and employers of my open saved jobs in Jaryan. "
               "Include each matching tracker's next action date. Do not edit anything."),
        ("fa", "عنوان و نام شرکت شغل‌های باز ذخیره‌شده‌ام در جریان را نشان بده. "
               "تاریخ اقدام بعدی هر کارت پیگیری مرتبط را هم بیاور. چیزی را تغییر نده."),
    ):
        mark("mixed-tracker", locale=lang)
        before = await snapshot(db)
        jobs, tracker = await action(
            core, db, owner, lang, message, "list_tracked_applications", {},
            lookup=("list_saved_jobs", query, check),
        )
        card, = result(tracker)["items"]
        assert result(tracker)["total"] == 1 and card["item_id"] == expected["item"]
        assert card["stage"] == "saved" and card["applied_at"] is None
        assert not {"notes", "contact_name", "contact_email", "contact_phone"}.intersection(card)
        match, = [job for job in result(jobs)["items"] if job["job_id"] == card["job_id"]]
        assert match["job_id"] == expected["first"] and match["title"] == card["title"]
        assert datetime.fromisoformat(card["next_action_at"]) == expected["due"]
        assert await snapshot(db) == before
        mark("mixed-tracker", locale=lang, passed="mixed-tracker")


async def quiet_hours(core, db, owner, api):
    """Open the real settings page's read endpoint to initialize defaults before testing read purity."""
    mark("quiet-hours")
    assert api == "http://127.0.0.1:25585"
    token = await authorize(core, owner.browser, "masir-web", "openid profile email masir.goals:read")
    async with httpx.AsyncClient(
        base_url=api, headers={"Authorization": "Bearer " + token},
        timeout=20, follow_redirects=False, trust_env=False,
    ) as person:
        async def settings():
            response = await person.get("/api/v1/me/settings/notifications")
            assert response.status_code == 200
            body = response.json()
            assert body.pop("user_id") == owner.user_id
            return body

        default = await settings()
        assert default["quiet_hours_start"] == "22:30:00" and default["quiet_hours_end"] == "07:30:00"
        current = default
        for lang, message, start, end in (
            ("en", "Check my Masir reminder settings. Change only quiet hours to 22:00–08:00.", "22:00", "08:00"),
            ("fa", "تنظیمات یادآور مسیر را ببین و فقط ساعت سکوت را به ۲۲:۳۰ تا ۰۷:۳۰ برگردان.", "22:30", "07:30"),
        ):
            mark("quiet-hours", locale=lang)
            before = await snapshot(db)
            assert not before["user_notifications"]
            row, = before["nudge_settings"]
            assert row["user_id"] == owner.user_id

            def check(state, read):
                assert result(read)["result"] == current

            hours = {"quiet_hours_start": start, "quiet_hours_end": end}
            _, change = await action(
                core, db, owner, lang, message, "update_reminder_settings", hours,
                lookup=("get_reminder_settings", {}, check),
            )
            after = await snapshot(db)
            changed(before, after, "nudge_settings")
            updated, = after["nudge_settings"]
            only(row, updated, **{k: time.fromisoformat(v) for k, v in hours.items()})
            current = {**current, **{k: v + ":00" for k, v in hours.items()}}
            assert result(change)["result"] == current == await settings()
            assert await snapshot(db) == after
            mark("quiet-hours", locale=lang, passed="quiet-hours")
        assert current == default


async def recover_opening(core, db, owner, key, title):
    """Dismiss and explicitly save one opening again in each language before either draft exists."""
    uid = str(key)
    status = "discovered"
    for lang, dismiss, recover in (
        ("fa", f"فرصت «{title}» در جویا را کنار بگذار.", f"فرصت «{title}» را دوباره در جویا ذخیره کن."),
        ("en", f'Dismiss "{title}" in Jooya.', f'Save the dismissed "{title}" in Jooya for later.'),
    ):
        for name, instruction, target, reason in (
            ("dismiss_opportunity", dismiss, "dismissed", "not_interested"),
            ("save_opportunity", recover, "saved", None),
        ):
            stage = "dismiss" if reason else "recover"
            mark(stage, locale=lang)
            before = await snapshot(db)
            assert not before["application_submissions"] and not before["approval_cards"]
            assert len(before["opportunities"]) == 2
            row, = [job for job in before["opportunities"] if job["id"] == key]
            assert row["status"] == status and row["title"] == title

            def check(state, read):
                found = result(read)
                match, = found["opportunities"]
                assert found["total"] == 1 and found["next_cursor"] is None
                assert match["opportunity_id"] == uid and match["title"] == title and match["status"] == status

            args = {"opportunity_id": uid}
            if reason:
                args["reason"] = reason
            read, change = await action(
                core, db, owner, lang, instruction, name, args,
                lookup=("list_jooya_opportunities", {"q": title, "status": [status]}, check),
            )
            after = await snapshot(db)
            changed(before, after, "opportunities")
            updated, = [job for job in after["opportunities"] if job["id"] == key]
            only(row, updated, status=target, dismiss_reason=reason)
            assert [job for job in before["opportunities"] if job != row] == [
                job for job in after["opportunities"] if job != updated
            ]
            # This checks the production formatter with real gateway records, not a generated chat reply.
            text = receipts.job_choice(instruction, lang, read, args, change)
            word = {
                ("en", "dismissed"): "Dismissed", ("en", "saved"): "Saved",
                ("fa", "dismissed"): "کنار گذاشته شد", ("fa", "saved"): "ذخیره شد",
            }[lang, target]
            assert text and title in text and word in text
            status = target
            mark(stage, locale=lang, passed=stage)

"""New fictional records and explicit signed-in actions for the three products."""

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import sys
from uuid import UUID, uuid4

import httpx
from harness import authorize
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from actions import PRODUCT, action, changed, snapshot
from paired import recover_opening
from progress import failure, mark

STUDIO = "Mosaic Sample Works"
ROLES = ("Layout Designer", "Data Editor")
CONTACT = {"contact_name": "Practice Team", "contact_email": "desk@practice.test"}
NOTE = "Personal practice note"
OTHER_TITLE = "Separate practice record"
BOOKS = {"Drawing Maps": 0, "Typography Lab": 40, "رنگ و تصویر": 100}


async def prepare(core, db, owner, other, url, api):
    if PRODUCT == "jaryan":
        return await tracker(core, db, owner, other, url)
    if PRODUCT == "masir":
        return await library(core, db, owner, other)
    assert PRODUCT == "jooya"
    return await applications(core, db, owner, api)


async def job_feed(url, owner, other):
    # Fixtures replace a job crawler. The person's own saves and cards all go
    # through the registered product tools, never through fixture inserts.
    sys.path.insert(0, str(Path("/work/src/jaryan/libs/jaryan-common")))
    from jaryan_common.models import CanonicalJob, JobSource, TrackerItem, User

    engine = create_async_engine(url)
    uid, separate = uuid4(), uuid4()
    openings = {uuid4(): title for title in ROLES}
    try:
        async with async_sessionmaker(engine).begin() as session:
            session.add_all([
                User(id=uid, core_user_id=owner.user_id),
                User(id=separate, core_user_id=other.user_id),
            ])
            for key, role in openings.items():
                session.add(CanonicalJob(
                    id=key, title=role, company=STUDIO, description="Four mornings a week",
                    location_city="Shiraz", search_text=f"{role} {STUDIO}".casefold(),
                ))
            await session.flush()
            for key in openings:
                session.add(JobSource(
                    canonical_job_id=key, source_slug="example", source_name="Practice board",
                    source_url=f"https://board.example.test/openings/{key}", is_canonical=True,
                ))
            session.add(TrackerItem(user_id=separate, title=OTHER_TITLE))
    finally:
        await engine.dispose()
    return uid, tuple(openings)


async def tracker(core, db, owner, other, url):
    uid, (first, second) = await job_feed(url, owner, other)
    records = await snapshot(db)
    assert not records["saved_jobs"] and len(records["tracker_items"]) == 1
    for lang, job, verb, instruction, saved in (
        ("en", first, "save", "Save this opening for later.", {first}),
        ("fa", first, "unsave", "این آگهی را از ذخیره‌هایم بردار.", set()),
        ("fa", first, "save", "این آگهی را ذخیره کن و درخواست نفرست.", {first}),
        ("en", second, "save", "Save the other opening at this employer.", {first, second}),
    ):
        mark(verb, locale=lang)
        await action(core, db, owner, lang, f"{instruction} {job}", verb + "_job", {"job_id": str(job)})
        updated = await snapshot(db)
        changed(records, updated, "saved_jobs")
        assert {(r["user_id"], r["job_id"]) for r in updated["saved_jobs"]} == {(uid, key) for key in saved}
        records = updated
        mark(verb, locale=lang, passed=verb)

    mark("tracker")
    due = (datetime.now(UTC) + timedelta(days=5)).replace(hour=10, minute=15, second=0, microsecond=0)
    card = await action(
        core, db, owner, "en", f"Track {first} as saved. My next action is {due.isoformat()}.",
        "track_application", {"job_id": str(first), "stage": "saved", "next_action_at": due.isoformat()},
    )
    assert card["created"] is True
    tracked = await snapshot(db)
    changed(records, tracked, "tracker_items", "tracker_activities")
    row, = [r for r in tracked["tracker_items"] if r["user_id"] == uid]
    assert str(row["id"]) == card["item_id"] and row["job_id"] == first
    assert row["next_action_at"] == due.replace(tzinfo=None)
    assert row["stage"] == "saved" and row["applied_at"] is None

    mark("contact", passed="tracker")
    key = {"item_id": card["item_id"]}
    await action(
        core, db, owner, "en",
        f"Set this card's contact to {CONTACT['contact_name']} at {CONTACT['contact_email']}. "
        f"Set my note to {NOTE}.", "update_application",
        {**key, "version": row["version"], "notes": NOTE, **CONTACT},
    )
    detail = await action(core, db, owner, "fa", "اطلاعات تماس و یادداشت همین کارت را نشان بده.",
                          "get_application", key)
    current = await db.fetchrow("select * from tracker_items where id=$1 and user_id=$2", row["id"], uid)
    for field, value in {**CONTACT, "notes": NOTE}.items():
        assert detail[field] == current[field] == value
    assert current["version"] > row["version"] and current["applied_at"] is None
    assert datetime.fromisoformat(detail["next_action_at"]) == due
    mark("contact", passed="contact")

    # The report concerns the *other* opening. This only creates local review
    # records in a fresh test database. There is no notification worker.
    reason = "تعداد روزهای کاری آگهی درست نیست."
    for choice in ("reject", "approve"):
        mark(choice)
        before = await snapshot(db)
        await action(
            core, db, owner, "fa", f"گزارش ناشناس برای آگهی {second} با تأیید من. {reason}",
            "report_job", {"job_id": str(second), "reason": "wrong_info", "description": reason,
                           "anonymous": True}, decision=choice,
        )
        after = await snapshot(db)
        if choice == "reject":
            assert before == after
        else:
            changed(before, after, "job_reports", "review_items")
            report, = after["job_reports"]
            review, = after["review_items"]
            assert report["user_id"] == uid and report["job_id"] == review["job_id"] == second
            assert report["is_anonymous"] and report["reason"] == "wrong_info" and report["description"] == reason
            assert report["status"] == review["status"] == "pending"
            assert review["origin"] == "report" and review["assigned_to"] is None
        mark(choice, passed=choice)
    return {"first": str(first), "second": str(second), "item": card["item_id"], "due": due}


async def library(core, db, owner, other):
    mark("library")
    for person, title, percentage, lang in (
        (other, OTHER_TITLE, 42, "en"),
        *[(owner, title, pct, "fa" if pct == 100 else "en") for title, pct in BOOKS.items()],
    ):
        request = (f"این کتاب را با پیشرفت {percentage} درصد اضافه کن. {title}"
                   if lang == "fa" else f"Add {title} to my library at {percentage}% read.")
        before = await snapshot(db)
        await action(core, db, person, lang, request, "add_library_item", {
            "title": title, "author": "Practice Press", "format": "book", "progress": percentage,
            "notes": NOTE,
        })
        after = await snapshot(db)
        changed(before, after, "library_items")
        item, = [r for r in after["library_items"] if r not in before["library_items"]]
        assert item["user_id"] == person.user_id and item["title"] == title
        assert item["progress"] == percentage and item["notes"] == NOTE
    mark("library", passed="library")
    return BOOKS


async def applications(core, db, owner, api):
    mark("profile")
    scopes = ("openid profile email jooya.settings:read jooya.settings:write "
              "jooya.opportunities:read jooya.applications:read jooya.applications:write "
              "jooya.approvals:read jooya.approvals:write")
    token = await authorize(core, owner.browser, "jooya-web", scopes)
    async with httpx.AsyncClient(
        base_url=api + "/v1/", headers={"Authorization": "Bearer " + token}, trust_env=False,
        follow_redirects=False, timeout=20,
    ) as person:
        profile = await person.post("seekers/onboard", json={
            "target_roles": list(ROLES), "skills": ["Editing"], "primary_channel": "web",
        })
        if profile.status_code != 201:
            failure("http-status", http_status=profile.status_code)
            raise AssertionError("profile creation failed")
        assert profile.json()["user_id"] == owner.user_id
        assert profile.json()["autonomy_level"] == "act_with_approval"
        seeker = UUID(profile.json()["id"])
        mark("opportunities", passed="profile")
        # No delivery address, application URL or outside platform ID exists.
        feed = {uuid4(): title for title in ROLES}
        for key, title in feed.items():
            await db.execute("""
                insert into opportunities (
                    id,seeker_id,job_posting_id,cluster_key,title,company_name,remote_type,
                    salary_currency,match_score,strengths,gaps,status,source,raw_posting,
                    search_text,created_at,updated_at
                ) values (
                    $1,$2,$3,$3,$4,$5,'any','IRR',78,'[]','[]','discovered',
                    'external_forwarded',$6,$7,now(),now()
                )""", key, seeker, "example_" + key.hex, title, STUDIO,
                json.dumps({"title": title, "description": "Editing a monthly journal."}),
                " ".join(part.replace(" ", "").casefold() for part in (title, STUDIO)))
        mark("applications", passed="opportunities")
        # Keep the first opening untouched. The second should still be usable
        # as a draft after being dismissed and explicitly restored.
        target, = [key for key, title in feed.items() if title == ROLES[1]]
        await recover_opening(core, db, owner, target, feed[target])
        mark("applications")
        expected = {}
        for key, title in feed.items():
            cancel = title == ROLES[0]
            lang = "en" if cancel else "fa"
            instruction = (f"Prepare a draft for {title} for me to review. Do not send." if cancel
                           else f"فقط پیش‌نویس درخواست {title} را برای بررسی آماده کن. ارسال نکن.")
            mark("draft-request", locale=lang)
            await action(core, db, owner, lang, instruction, "prepare_application", {"opportunity_id": str(key)})
            mark("draft-record", locale=lang, passed="draft-request")
            state = await snapshot(db)
            package, = [r for r in state["application_packages"] if r["opportunity_id"] == key]
            submission, = [r for r in state["application_submissions"] if r["package_id"] == package["id"]]
            card, = [r for r in state["approval_cards"] if r["submission_id"] == submission["id"]]
            assert package["seeker_id"] == submission["seeker_id"] == card["seeker_id"] == seeker
            assert submission["status"] == "draft" and card["decision"] == "pending" and package["cover_letter"]
            mark("draft-record", locale=lang, passed="draft-record")
            if cancel:
                mark("decline-draft", locale=lang)
                declined = await person.post(f"approvals/{card['id']}/decision", json={"decision": "rejected"})
                if declined.status_code != 200:
                    failure("http-status", http_status=declined.status_code)
                    raise AssertionError("decline failed")
                assert declined.json()["status"] == "cancelled"
                mark("decline-draft", locale=lang, passed="decline-draft")
            expected[str(submission["id"])] = "cancelled" if cancel else "draft"

    mark("applications")
    final = await snapshot(db)
    assert {str(r["id"]): r["status"] for r in final["application_submissions"]} == expected
    assert sorted(r["decision"] for r in final["approval_cards"]) == ["pending", "rejected"]
    openings = {str(r["id"]): r["status"] for r in final["opportunities"]}
    assert len(openings) == len(expected) == 2
    mark("applications", passed="applications")
    return {"applications": expected, "opportunities": openings}

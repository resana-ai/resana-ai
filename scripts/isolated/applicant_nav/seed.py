"""Use each pinned product's own ORM in its own virtual environment."""

import asyncio
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def careers(db, org, owner, now):
    from kadr_api.models import Department, Job, JobPosting, Org
    from kadr_api.models.system import CareersSite

    config = {
        "headline": {"en": "Build a better store", "fa": "فروشگاه بهتری بسازیم"},
        "faq": [{
            "q": {"en": "How do I meet the team?", "fa": "چطور با تیم آشنا شوم؟"},
            "a": {"en": "Join a studio visit.", "fa": "به بازدید استودیو بیایید."},
        }],
    }
    db.add(Org(id=org, tenant_id=org, name="سرو", name_en="Juniper", slug="juniper"))
    db.add(CareersSite(id=org, tenant_id=org, slug="juniper", draft=config,
                       published=config, published_version=1))
    for slug, fa, en, city, team, description_fa, description_en in (
        ("designer", "طراح محصول", "Product Designer", "Karaj", "Studio",
         "رابط خرید را طراحی کنید.", "Design the checkout experience."),
        ("analyst", "تحلیلگر فروش", "Sales Analyst", "Shiraz", "Sales",
         "روند فروش را بررسی کنید.", "Study weekly sales trends."),
    ):
        department = "dep_" + slug
        job = "job_" + slug
        db.add(Department(id=department, tenant_id=org, name=team))
        db.add(Job(
            id=job, tenant_id=org, slug=slug, title=fa, title_en=en,
            description_fa=description_fa, description_en=description_en,
            city=city, department_id=department, status="open", published_at=now,
            owner_id=owner, created_by=owner,
        ))
        db.add(JobPosting(
            id="post_" + slug, tenant_id=org, job_id=job, channel="careers",
            mode="careers", status="published", tracking_code="card" + slug,
            posted_at=now, created_by=owner,
        ))


def portal(db, org, owner, now, people):
    from pazira_api.ids import new_id
    from pazira_api.models import (
        AgendaItem, Contract, ContractTemplate, Document, NewHire, OrgSettings, Task, TemplateVersion,
    )
    from pazira_api.settings import Settings
    from pazira_common.crypto import FieldCipher, contact_key

    key = Settings().secret_bytes
    cipher = FieldCipher(key)
    db.add(OrgSettings(tenant_id=org, employer={"legal_name": "Juniper"}))
    template, version = new_id("tpl"), new_id("tv")
    db.add(ContractTemplate(id=template, tenant_id=org, kind="temporary", name="Studio"))
    db.add(TemplateVersion(
        id=version, tenant_id=org, template_id=template, number=1, title="Studio",
        status="approved", approved_at=now, approved_by=owner,
    ))
    for index, person in enumerate(people):
        actor, lang = person["user_id"], person["lang"]
        start = now + timedelta(days=8 + index)
        mobile = f"0912000000{index}"
        hire = new_id("nh")
        db.add(NewHire(
            id=hire, tenant_id=org, created_by=owner, name_fa=person["name"], name_search=person["name"],
            resana_user_id=actor, position_title="Designer", language=lang,
            mobile_cipher=cipher.encrypt(org, mobile), mobile_key=contact_key(key, org, mobile),
            mobile_masked=f"0912***000{index}", start_date=start.date(), status="preboarding",
            invited_at=now - timedelta(days=1), claimed_at=now, consented_at=now,
        ))
        db.add(Task(
            id=new_id("tsk"), tenant_id=org, new_hire_id=hire, title_en="Read the studio handbook",
            title_fa="مطالعه راهنمای استودیو", owner_role="new_hire", assignee_user_id=actor,
            active=True, gate="offer_accepted", status="pending", due_date=start.date(),
        ))
        db.add(AgendaItem(
            id=new_id("agd"), tenant_id=org, new_hire_id=hire, published_at=now,
            starts_at=start, title=person["agenda"], place=person["place"],
        ))
        db.add(Document(
            id=new_id("doc"), tenant_id=org, new_hire_id=hire, requested_at=now, kind="other",
            title_en="Badge photo", title_fa="عکس کارت", justification=person["why"],
        ))
        html = "<p>" + person["text"] + "</p>"
        db.add(Contract(
            id=new_id("ctr"), tenant_id=org, new_hire_id=hire, template_version_id=version,
            status="sent", kind="temporary", language=lang, created_by=owner,
            variables_cipher=cipher.encrypt(org, "{}"), body_cipher=cipher.encrypt(org, html),
            sha256=sha256(html.encode()).hexdigest(), pdf_status="ready", term_start=start.date(),
            signing_deadline=start.date(), sent_at=now, sent_by=owner,
        ))


async def main():
    assert Path.cwd() == Path("/work") and Path(".resana-opensandbox").is_file()
    assert json.loads(Path("output/runtime.json").read_bytes())["task"] == "applicant-nav"
    slug = os.environ["APPLICANT_PRODUCT"]
    if slug == "pazir":
        from pazira_api.db import tenant_session
        dsn = os.environ["PAZIRA_DATABASE_URL"]
    else:
        assert slug == "kadr"
        from kadr_api.db import tenant_session
        dsn = os.environ["KADR_DATABASE_URL"]
    url = make_url(dsn)
    assert (url.host, url.port, url.database) == ("127.0.0.1", 25580, "career_" + slug)
    data = json.load(sys.stdin)
    org, owner = data["org"], data["owner"]
    engine = create_async_engine(url)
    try:
        async with tenant_session(async_sessionmaker(engine), org) as db:
            now = datetime.now(UTC)
            if slug == "pazir":
                portal(db, org, owner, now, data["people"])
            else:
                careers(db, org, owner, now)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())

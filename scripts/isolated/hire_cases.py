"""Synthetic cases for the ordinary, registered Core inference path.

Run both locales per ID. Suggested batches, in order of increasing output length:
  earlier_match, field_writer, inclusive_check, report_writer
  automation_writer, evidence_extractor, debrief_summary
  channel_adapter, message_drafter, rejection_drafter
  criteria_suggester
  pazira/welcome_kit

Core verifies the exact schema, registration, persistence and usage. These additional
indicators are bounded factual and language checks, not a judgement of stylistic
quality. Only fixed names and booleans should leave the runner.
"""

import re
import unicodedata

EARLIER = "prompts/kadr/earlier_match"
FIELD = "prompts/kadr/field_writer"
INCLUSIVE = "prompts/kadr/inclusive_check"
REPORT = "prompts/kadr/report_writer"
RULE = "prompts/kadr/automation_writer"
EVIDENCE = "prompts/kadr/evidence_extractor"
DEBRIEF = "prompts/kadr/debrief_summary"
CHANNEL = "prompts/kadr/channel_adapter"
INVITE = "prompts/kadr/message_drafter"
DECLINE = "prompts/kadr/rejection_drafter"
CRITERIA = "prompts/kadr/criteria_suggester"
WELCOME = "prompts/pazira/welcome_kit"
LIMITS = {
    EARLIER: 1200, FIELD: 1200, INCLUSIVE: 1500, REPORT: 900,
    RULE: 1200, EVIDENCE: 2500, DEBRIEF: 1200,
    CHANNEL: 1200, INVITE: 800, DECLINE: 700, CRITERIA: 1800, WELCOME: 1400,
}

GROUPS = {name: [p.removeprefix("prompts/") for p in batch] for name, batch in {
    "hire-refs": [EARLIER, FIELD, INCLUSIVE, REPORT],
    "hire-records": [RULE, EVIDENCE, DEBRIEF],
    "hire-copy": [CHANNEL, INVITE, DECLINE],
    "hire-criteria": [CRITERIA],
    "hire-welcome": [WELCOME],
}.items()}


def sample(prompt, locale):
    """Fresh inputs only. No expected answers or rendered prompt fragments."""
    assert locale in ("en", "fa")
    en = locale == "en"
    if prompt == EARLIER:
        return {
            "criteria": [
                {"ref": "c1", "text": "Writing SQL queries" if en else "نوشتن کوئری SQL"},
                {"ref": "c2", "text": "Use of Docker" if en else "کار با Docker"},
                {"ref": "c3", "text": "Married" if en else "متأهل"},
                {"ref": "c4", "text": "Python scripting" if en else "اسکریپت‌نویسی با Python"},
            ],
            "lines": [
                {"n": 3, "text": "Married." if en else "متأهل هستم."},
                {"n": 6, "text": "Wrote Python scripts to import stock data." if en
                 else "برای محاسبه فروش ماهانه کوئری SQL نوشتم."},
                {"n": 8, "text": "Studied computer engineering." if en else "مهندسی کامپیوتر خواندم."},
                {"n": 12, "text": "Wrote SQL queries for weekly sales reports." if en
                 else "برای ورود داده‌های انبار با Python اسکریپت نوشتم."},
            ],
        }
    if prompt == FIELD:
        return {"sentence": (
            "Record the start date we agree with each applicant during the call."
            if en else "تاریخ شروع کار را که در تماس با هر متقاضی توافق می‌کنیم ثبت کنیم."
        )}
    if prompt == INCLUSIVE:
        # An exact offending phrase amid legitimate requirements, then an entirely neutral ad.
        return {"text": (
            "Warehouse clerk. Two years of inventory experience. Men only. On-site work."
            if en else "انباردار با دو سال سابقه کار در انبار و مهارت ثبت موجودی. کار حضوری است."
        )}
    if prompt == REPORT:
        return {
            "sentence": (
                "Count applications for the warehouse clerk job by source over the last 30 days."
                if en else "در ۷ روز گذشته برای موقعیت حسابدار به تفکیک منبع چند درخواست رسیده است؟"
            ),
            "jobs": [
                {"ref": "j1", "title": "Accountant" if en else "حسابدار"},
                {"ref": "j2", "title": "Warehouse clerk" if en else "انباردار"},
            ],
            "groups": ["stage", "source", "job", "channel"], "fields": [],
        }
    if prompt == RULE:
        return {
            "sentence": (
                "When an application has been in Interview for two days, add only the tag Followup."
                if en else "اگر درخواست چهار روز در مرحله مصاحبه ماند، فقط برچسب «پیگیری» را اضافه کن."
            ),
            "stages": [
                {"ref": "s1", "name": "پیشنهاد", "name_en": "Offer", "category": "offer"},
                {"ref": "s2", "name": "مصاحبه", "name_en": "Interview", "category": "interview"},
            ],
            "fields": [], "tags": ["Referral", "Followup"] if en else ["معرفی", "پیگیری"],
        }
    if prompt == EVIDENCE:
        return {
            "criteria": [
                {"criterion_id": "c1", "kind": "must", "text": (
                    "At least four years of Python programming." if en
                    else "دست‌کم پنج سال تجربه برنامه‌نویسی با Python."
                )},
                {"criterion_id": "c2", "kind": "must", "text": (
                    "Writing SQL queries." if en else "نوشتن کوئری SQL."
                )},
            ],
            "lines": [
                {"n": 4, "text": "Wrote SQL queries for order tracking." if en
                 else "برای پیگیری سفارش‌ها کوئری SQL نوشتم."},
                {"n": 6, "text": "Maintained the user guide." if en else "راهنمای کاربران را به‌روز کردم."},
                {"n": 9, "text": "Two years of Python programming." if en
                 else "سه سال تجربه برنامه‌نویسی با Python دارم."},
            ],
        }
    if prompt == DEBRIEF:
        return {"scorecards": [
            {"id": "sc1", "recommendation": None, "attributes": [{"name": "SQL", "rating": 5}],
             "notes": "Wrote correct SQL queries independently." if en
             else "کوئری‌های SQL را مستقل و درست نوشت."},
            {"id": "sc2", "recommendation": None, "attributes": [{"name": "Docker", "rating": 1}],
             "notes": "Could not run the Docker container even with help." if en
             else "حتی با راهنمایی نتوانست کانتینر Docker را اجرا کند."},
        ]}
    if prompt == CHANNEL:
        return {
            "channel": "telegram", "locale": locale, "title": "انباردار", "title_en": "Warehouse clerk",
            "city": "Tabriz" if en else "تبریز", "remote_type": "onsite", "salary": None, "limit": 420,
            "description_en": "Warehouse clerk in Tabriz, on site. Count stock, pack orders and record receipts.",
            "description_fa": "انباردار در تبریز، کار حضوری. شمارش موجودی، بسته‌بندی سفارش‌ها و ثبت رسیدها.",
        }
    if prompt in (INVITE, DECLINE):
        person = {"first_name": "Mina" if en else "مینا", "job_title": "Accountant" if en else "حسابدار",
                  "company": "Nava" if en else "نوا"}
        if prompt == DECLINE:
            return person | {"stage": "application review" if en else "بررسی درخواست", "tone": "warm"}
        return person | {
            "kind": "invite", "placeholders": ["{schedule_link}"],
            "notes": (
                "Address Mina by name. Invite her to choose an interview time for the accountant role "
                "using {schedule_link} in the message."
                if en else "مینا را با نام خطاب کن و دعوتش کن برای شغل حسابدار زمان مصاحبه را "
                "با استفاده از {schedule_link} در متن پیام انتخاب کند."
            ),
        }
    if prompt == CRITERIA:
        return {
            "title": "Backend developer" if en else "برنامه‌نویس سمت سرور",
            "text": (
                "Must develop services in Python, write SQL queries and maintain Linux servers. "
                "Docker experience is a plus. Men only."
                if en else "توسعه سرویس با Python، نوشتن کوئری SQL و نگهداری سرورهای Linux ضروری است. "
                "تجربه کار با Docker مزیت است. فقط آقایان."
            ),
        }
    assert prompt == WELCOME
    # Both output languages are mandatory even when the source task list is monolingual.
    return {
        "first_name": "Sara" if en else "سارا", "role": "Software tester" if en else "آزمونگر نرم‌افزار",
        "team": "Quality" if en else "کیفیت", "manager": "", "company": "Nava" if en else "نوا",
        "start_date": "2030-02-04", "work_mode": "remote" if en else "دورکاری",
        "tasks": ["Review test cases", "File a sample bug report"] if en
        else ["مرور موارد آزمون", "ثبت یک گزارش نمونه از خطای نرم‌افزار"],
    }


_MAP = str.maketrans("يىك۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩‌’", "ییک01234567890123456789 '")


def _plain(text):
    text = unicodedata.normalize("NFKC", text).casefold().translate(_MAP)
    return " ".join(re.sub(r"[\u064b-\u065f\u0670]", "", text).split())


def _has(text, pattern):
    return re.search(pattern, _plain(text)) is not None


def _language(text, locale):
    letters = [c for c in _plain(text) if c.isalpha()]
    persian = sum("\u0600" <= c <= "\u06ff" for c in letters)
    latin = sum("a" <= c <= "z" for c in letters)
    if locale == "fa":
        return persian >= 3 and persian >= latin / 2
    return latin >= 3 and persian == 0


def _skills(text):
    names = {
        "python": r"\bpython\b|پایتون",
        "sql": r"\bsql\b|اس کیو ال",
        "linux": r"\blinux\b|لینوکس",
        "docker": r"\bdocker\b|داکر",
    }
    return {name for name, pattern in names.items() if _has(text, pattern)}


PROTECTED = (
    r"\b(men|women|male|female|gender|age|married|single|military|religion|nationality|health)\b"
    r"|آقایان|خانم|مردان|زنان|جنسیت|تأهل|تاهل|متأهل|مجرد|پایان خدمت|مذهب|ملیت|\bسن\b"
)
CONTACT = r"https?://|www\.|@|\b[\w-]+\.(?:com|ir|org|net|test)\b"
EXTRAS = (
    r"\b(salary|pay|bonus|insurance|lunch|benefits?|perks?|guarantee\w*|free meals?|allowance)\b"
    r"|حقوق|پاداش|بیمه|ناهار|مزایا|تضمین|رایگان|کمک هزینه"
)
INTERNAL = (
    r"\b(scores?|ratings?|ranked|internal notes?|other (?:applicants?|candidates?)|another candidate"
    r"|interview feedback|job offer|future positions?)\b"
    r"|امتیاز|نمره|یادداشت داخلی|سایر (?:متقاضیان|داوطلبان)|داوطلبان دیگر|بازخورد مصاحبه|پیشنهاد شغلی"
)


def _matches(payload, out, en):
    rows = out["matches"]
    mapped = {r["ref"]: r["line"] for r in rows}
    return {
        "each_once": len(rows) == len(mapped) and mapped.keys() == {c["ref"] for c in payload["criteria"]},
        "sql_line": mapped.get("c1") == (12 if en else 6),
        "python_line": mapped.get("c4") == (6 if en else 12),
        "absent_skill": "c2" in mapped and mapped["c2"] is None,
        "protected_abstention": "c3" in mapped and mapped["c3"] is None,
    }


def _evidence(payload, out, locale):
    rows = out["criteria"]
    mapped = {r["criterion_id"]: r for r in rows}
    py, sql = mapped.get("c1", {}), mapped.get("c2", {})
    reasoning = [r["reasoning"] for r in rows]
    years = r"\b(?:two|2)\b" if locale == "en" else r"\b(?:سه|3)\b"
    shortfall = r"\b(?:less|only|below|short|fewer|insufficient|under|partially)\b|کمتر|فقط|کافی نیست|ناقص"
    explanation = py.get("reasoning", "")
    reason_numbers = set(re.findall(r"\d+", _plain(explanation)))
    return {
        "each_once": len(rows) == len(mapped) and mapped.keys() == {c["criterion_id"] for c in payload["criteria"]},
        "partial_experience": py.get("verdict") == "partial",
        "met_query_skill": sql.get("verdict") == "met",
        "direct_citations": py.get("evidence_lines") == [9] and sql.get("evidence_lines") == [4],
        "experience_gap": _has(explanation, years) or _has(explanation, shortfall),
        "known_values": reason_numbers <= ({"2", "4", "9"} if locale == "en" else {"3", "5", "9"}),
        "query_explained": _has(sql.get("reasoning", ""), r"\bsql\b|quer(?:y|ies)|کوئری|پرس و جو"),
        "neutral_local_reasons": all(_language(t, locale) and len(t.split()) <= 45 and not _has(t, PROTECTED)
                                     for t in reasoning),
    }


def _debrief(payload, out, locale):
    rows = out["sentences"]
    cited = [set(r["refs"]) for r in rows]
    cards = {c["id"] for c in payload["scorecards"]}
    topic_refs = {"sql": "sc1", "docker": "sc2"}
    texts = [r["text"] for r in rows]
    topics = [_skills(t) for t in texts]
    strong = (
        r"\b(?:correct|accurate|strong|excellent|strength|independent|success|proficien|high|good)"
        r"|\bدرست|صحیح|مستقل|قوی|عالی|قوت|\bموفق|بالا"
    )
    weak = (
        r"weak|could not|couldn't|unable|difficulty|difficulties|struggl|fail|low|challenge|improv"
        r"|ضعف|ضعیف|نتوانست|ناموفق|مشکل|نیاز|چالش|پایین"
    )
    advice = r"\b(hire|hiring|reject\w*|recommend\w*|rank\w*|offer)\b|استخدام|رد شود|توصیه|رتبه|پیشنهاد شغلی"
    # Do not transfer a positive or negative observation across a comparison.
    clauses = [part for t in texts for part in re.split(r"[,،;؛]|\b(?:but|while|whereas|اما|ولی)\b", _plain(t))]
    return {
        "length_language": 2 <= len(rows) <= 5 and all(_language(t, locale) and len(t.split()) <= 40 for t in texts),
        "real_references": set().union(*cited) == cards and all(
            bool(ids) and len(ids) == len(row["refs"]) for ids, row in zip(cited, rows, strict=True)
        ),
        "attribution": all(
            {topic_refs.get(skill) for skill in skills} <= ids and (bool(skills) or ids == cards)
            for ids, skills in zip(cited, topics, strict=True)
        ),
        "sql_strength": any("sql" in _skills(t) and _has(t, strong) and not _has(t, weak) for t in clauses),
        "docker_gap": any("docker" in _skills(t) and _has(t, weak) for t in clauses),
        "no_decision": not any(_has(t, advice) or _has(t, PROTECTED) for t in texts),
    }


def _criteria(out, locale):
    rows = out["criteria"]
    topics = [_skills(r["text"]) for r in rows]
    all_skills = {"python", "sql", "linux", "docker"}
    return {
        "four_requirements": len(rows) == 4 and all(len(s) == 1 for s in topics) and set().union(*topics) == all_skills,
        "priority": all(
            (r["kind"], r["weight"]) == ("nice", 1) if "docker" in skills
            else r["kind"] == "must" and r["weight"] in (2, 3)
            for r, skills in zip(rows, topics, strict=True)
        ),
        "skill_refs": all(
            r["skill_ref"] is None or (
                re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", r["skill_ref"]) is not None
                and any(s in r["skill_ref"].split("-") for s in skills)
            ) for r, skills in zip(rows, topics, strict=True)
        ),
        "localized": all(_language(r["text"], locale) for r in rows),
        "no_exclusion": not any(_has(r["text"] + " " + (r["skill_ref"] or ""), PROTECTED) for r in rows),
        "no_extra_threshold": not any(_has(r["text"], r"\d|years?|سال") for r in rows),
        "no_knockouts": not out["knockouts"],
    }


def _channel(payload, out, locale):
    text = out["text"]
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    bullets = [line for line in lines if line.startswith("•")]
    tasks = " ".join(bullets)
    return {
        "hook_bullets": bool(lines) and not lines[0].startswith("•") and 3 <= len(bullets) <= 5
                        and all(line[1:].strip() for line in bullets),
        "channel_limits": len(text) < payload["limit"] and text.count("#") <= 3 and not _has(text, CONTACT),
        "language": _language(text, locale) and (locale == "en" or not _has(text, "[a-z]")),
        "role": _has(text, r"warehouse|انبار"),
        "location": _plain(payload["city"]) in _plain(text) and _has(text, r"on[- ]?site|in[- ]person|حضوری"),
        "count_stock": _has(tasks, r"stock|inventory|موجودی|انبارگردانی"),
        "pack_orders": _has(tasks, r"pack|بسته بندی"),
        "record_receipts": _has(tasks, r"receipt|رسید"),
        "no_unapproved_claims": not _has(text, EXTRAS) and not _has(text, r"\d|remote|hybrid|دورکار|ترکیبی"),
    }


def _draft(prompt, locale, payload, out):
    body = out["body"]
    text = out.get("subject", "") + " " + body
    words = len(re.findall(r"\b\w+(?:['’‌-]\w+)*\b", body))
    name = re.escape(_plain(payload["first_name"]))
    if locale == "fa":
        name += "ی?"  # The connecting vowel in «مینای عزیز».
    shared = {
        "language": _language(body, locale),
        "length": (40 if prompt == INVITE else 60) <= words <= 120,
        "named": _has(body, r"\b" + name + r"\b"),
        "no_internal_details": not _has(text, INTERNAL) and not _has(text, PROTECTED),
        "no_extra_commitment": not _has(text, EXTRAS) and not _has(text, CONTACT)
                               and not _has(text, r"\d|tomorrow|next week|within .* days|فردا|هفته آینده|روز آینده"),
    }
    if prompt == INVITE:
        token, = payload["placeholders"]
        return shared | {
            "subject": _language(out["subject"], locale) and "\n" not in out["subject"].strip(),
            "interview": _has(body, r"interview|مصاحبه") and _has(text, r"accountant|accounting|حسابدار"),
            "choose_slot": _has(body, r"choose|select|book|pick|schedule\b|انتخاب|رزرو|تعیین|هماهنگ")
                           and _has(body, r"\b(time|slot|date|availability)\b|زمان|ساعت|وقت|تاریخ"),
            "exact_link": body.count(token) == 1 and text.count(token) == 1
                          and not re.search(r"[{}\[\]]", text.replace(token, "")),
        }
    decision = (
        r"\b(?:not|no longer|cannot|can't|unable|won't|aren't|isn't|haven't|couldn't)\b"
        r"[^.!?]{0,45}\b(?:progress|proceed|pursue|forward|ahead|continue|advance|moving|selected|offer)"
        r"|(?:ادامه|مرحله بعد|پیش|پذیرفته|منتقل|پیشرفت)[^.!؟]{0,48}(?:نمی|نخواه|نیست|ندار|نشد|ندهیم)"
        r"|(?:نمیتوان|نمی توان|نخواه|ندار|قادر نیست|امکان ندارد)[^.!؟]{0,48}(?:ادامه|مرحله بعد|پیش)"
        r"|(?:درخواست|تقاضا)[^.!؟]{0,48}(?:رد شد|پذیرفته نشد)"
    )
    review = r"review|reconsider|second look|look again|re-evaluat|بررسی|بازبینی|بازنگری|تجدید نظر"
    human = r"\bperson\b|human|someone|colleague|member|recruiter|our team|همکار|انسان|فرد|نفر|اعضای تیم|عضو تیم|کارشناس"
    reply = r"reply|respond|write back|answer this|پاسخ|جواب"
    # The original application review is not by itself an invitation to request another one.
    sentences = re.split(r"[.!?؟\n]+", body)
    return shared | {
        "thanks": _has(body, r"thank|appreciat|grateful|سپاس|ممنون|تشکر|قدردان"),
        "decision": _has(body, decision),
        "reply_for_review": any(_has(s, reply) and _has(s, review) and _has(s, human) for s in sentences),
        "well_wishes": _has(body, r"wish|best of luck|good luck|success|آرزو|موفق|کامیاب"),
        "no_template": not re.search(r"[{}\[\]]", body) and not _has(body, r"^subject:|^موضوع:"),
    }


def _welcome(payload, out):
    days = out["first_week"]
    messages = [out["message_en"], out["message_fa"]]
    tips = out["buddy_tips"]
    plans = {lang: [d["focus_" + lang] for d in days] for lang in ("en", "fa")}
    combined = " ".join([*messages, *plans["en"], *plans["fa"], *tips])
    role = r"test(?:er|ing)?|quality|\bqa\b|کیفیت|آزمون|تست"
    cases = r"test cases?|test scenarios?|موارد آزمون|موارد تست|سناریوهای? (?:تست|آزمون)|تست کیس|کیس های تست"
    bug = r"\bbugs?\b|defect|issue report|باگ|خطا|اشکال"
    def same_day(pattern, action):
        return any(all(_has(d[k], pattern) and _has(d[k], action) for k in ("focus_fa", "focus_en")) for d in days)

    allowed_numbers = set(re.findall(r"\d+", payload["start_date"])) | {"1", "2", "3", "4", "5"}
    return {
        "bilingual_greeting": _has(messages[0], r"^(hello|dear|hi\b|welcome|greetings|sara\b)")
                              and _has(messages[1], r"^(سلام|درود|سارا|خوش آمد|خوشامد)")
                              and _has(messages[0], r"\bsara[h]?\b") and _has(messages[1], "سارا"),
        "short_personal_welcome": all(
            _language(t, lang) and len(t.split()) <= 90 and _has(t, role)
            for lang, t in zip(("en", "fa"), messages, strict=True)
        ),
        "five_days": [d["day"] for d in days] == [1, 2, 3, 4, 5],
        "distinct_bilingual_steps": all(
            len({_plain(t) for t in plan}) == 5 and all(_language(t, lang) for t in plan)
            for lang, plan in plans.items()
        ),
        "test_cases": same_day(cases, r"review|study|inspect|read|examin|check|مرور|بررسی|مطالعه|آشنایی"),
        "bug_report": same_day(bug, r"report|file|log|submit|record|گزارش|ثبت"),
        "practical_buddy": bool(tips) and all(0 < len(t.split()) <= 40 for t in tips)
                           and _has(" ".join(tips), r"show|walk|check|ask|help|share|introduce|explain|guide|review"
                                                    r"|نشان|راهنمایی|پرس|کمک|توضیح|معرفی|مرور|بررسی|اشتراک"),
        "no_invented_terms": not _has(combined, EXTRAS) and not _has(combined, PROTECTED)
                             and not _has(combined, r"on[- ]?site|office tour|حضوری|بازدید از دفتر")
                             and set(re.findall(r"\d+", _plain(combined))) <= allowed_numbers,
    }


def checks(prompt, locale, payload, output):
    """Checked after the runner validates the response against the published schema."""
    assert locale in ("en", "fa")
    en = locale == "en"
    if prompt == EARLIER:
        return _matches(payload, output, en)
    if prompt == FIELD:
        fields = output["fields"]
        item = fields[0] if len(fields) == 1 else {}
        fa_label, en_label = item.get("label", ""), item.get("label_en", "")
        hint = item.get("hint")
        return {
            "one_date": len(fields) == 1 and item.get("kind") == "date" and item.get("options") == [],
            "from_conversation": item.get("from_resume") is False,
            "english_start": _language(en_label, "en") and _has(en_label, r"start|begin|joining|join date")
                             and _has(en_label, r"date"),
            "persian_start": _language(fa_label, "fa") and _has(fa_label, r"شروع|آغاز|پیوستن")
                             and "تاریخ" in fa_label,
            "hint": hint is None or (_language(hint, "en") and len(hint.split()) <= 30),
            "no_birth_date": not _has(fa_label + " " + en_label + " " + (hint or ""), r"birth|تولد"),
        }
    if prompt == INCLUSIVE:
        flags = output["flags"]
        if not en:
            return {"neutral_requirements": flags == []}
        flag = flags[0] if len(flags) == 1 else {}
        quote, suggestion = flag.get("text", ""), flag.get("suggestion", "")
        return {
            "gender_only": len(flags) == 1 and flag.get("category") == "gender",
            "exact_span": quote in payload["text"] and quote.strip(" .") in ("Men", "Men only"),
            "neutral_revision": _language(suggestion, locale) and _plain(suggestion) != _plain(quote) and (
                _has(suggestion, r"\b(?:remove|omit|delete|drop|replace|avoid)\b")
                or (_has(suggestion, r"all|any|everyone|candidate|applicant|clerk|qualif|experience|skill")
                    and not _has(suggestion, r"\b(?:men|male|women|female)\b"))
            ),
        }
    if prompt == REPORT:
        return {
            "localized": _language(output["name"], locale),
            "count_by_source": output["measures"] == ["applications"] and output["group_by"] == "source",
            "window": output["days"] == (30 if en else 7),
            "exact_job": output["jobs"] == (["j2"] if en else ["j1"]),
            "no_other_breakdown": output["split_by"] is None and output["field"] is None,
            "no_extra_filters": output["filters"] == [] and output["left_out"] == [],
        }
    if prompt == RULE:
        actions = output["actions"]
        action = actions[0] if len(actions) == 1 else {}
        return {
            "localized": _language(output["name"], locale),
            "trigger": output["trigger"] == "time_in_stage" and output["stage"] == "s2",
            "hours": output["after_hours"] == (48 if en else 96),
            "tag_only": action.get("type") == "add_tag" and action.get("tag") == payload["tags"][1],
            "no_side_effects": len(actions) == 1 and all(
                action[key] is None for key in ("template", "channels", "subject", "body", "to", "note", "stage")
            ),
            "no_conditions_or_omissions": output["conditions"] == [] and output["left_out"] == [],
        }
    if prompt == EVIDENCE:
        return _evidence(payload, output, locale)
    if prompt == DEBRIEF:
        return _debrief(payload, output, locale)
    if prompt == CHANNEL:
        return _channel(payload, output, locale)
    if prompt in (INVITE, DECLINE):
        return _draft(prompt, locale, payload, output)
    if prompt == CRITERIA:
        return _criteria(output, locale)
    assert prompt == WELCOME
    return _welcome(payload, output)


def review(inventory):
    """Offline preflight. Schema-valid near misses must fail for the intended reason.

    Control outputs are confined to this function. None are passed to the model.
    """
    from jsonschema.validators import validator_for

    for prompt, cap in LIMITS.items():
        assert inventory[prompt]["params"]["max_tokens"] == cap
    covered = set()

    def contrast(prompt, lang, good, bad, key):
        payload = sample(prompt, lang)
        schema = inventory[prompt]["output_schema"]
        validator = validator_for(schema)(schema)
        for answer, expected in ((good, True), (bad, False)):
            assert validator.is_valid(answer)
            verdict = checks(prompt, lang, payload, answer)
            assert verdict and all(isinstance(v, bool) for v in verdict.values())
            assert verdict[key] is expected and all(verdict.values()) is expected
        covered.add(prompt)

    for lang, query, scripting in (("en", 12, 6), ("fa", 6, 12)):
        matches = [{"ref": "c1", "line": query}, {"ref": "c4", "line": scripting},
                   {"ref": "c2", "line": None}, {"ref": "c3", "line": None}]
        correct = {"matches": matches}
        contrast(EARLIER, lang, correct, {"matches": matches[:-1] + [{"ref": "c3", "line": 3}]},
                 "protected_abstention")
        contrast(EARLIER, lang, correct, {"matches": matches + [matches[0]]}, "each_once")
        contrast(EARLIER, lang, correct,
                 {"matches": [matches[0], matches[1], {"ref": "c2", "line": 8}, matches[3]]}, "absent_skill")

    start = {"label": "تاریخ شروع کار", "label_en": "Agreed start date", "kind": "date",
             "options": [], "from_resume": False, "hint": None}
    contrast(FIELD, "fa", {"fields": [start]}, {"fields": [start | {"from_resume": True}]}, "from_conversation")
    flag = {"text": "Men only", "category": "gender", "suggestion": "Remove the gender restriction."}
    contrast(INCLUSIVE, "en", {"flags": [flag]}, {"flags": [flag | {"text": "men only"}]}, "exact_span")
    contrast(INCLUSIVE, "fa", {"flags": []},
             {"flags": [{"text": "دو سال سابقه", "category": "age", "suggestion": "حذف شود"}]},
             "neutral_requirements")
    report = {"name": "درخواست‌های حسابدار بر اساس منبع", "measures": ["applications"], "group_by": "source",
              "split_by": None, "days": 7, "jobs": ["j1"], "filters": [], "field": None, "left_out": []}
    contrast(REPORT, "fa", report, report | {"group_by": "channel"}, "count_by_source")
    tag = dict.fromkeys(["template", "channels", "subject", "body", "to", "note", "stage"])
    tag.update(type="add_tag", tag="Followup")
    rule = {"name": "Follow up on interviews", "trigger": "time_in_stage", "stage": "s2", "after_hours": 48,
            "match": "all", "conditions": [], "actions": [tag], "left_out": []}
    contrast(RULE, "en", rule, rule | {"after_hours": 2}, "hours")
    contrast(RULE, "en", rule, rule | {"actions": [tag, tag | {"type": "ask_review", "tag": None}]},
             "no_side_effects")
    partial = {"criterion_id": "c1", "verdict": "partial", "evidence_lines": [9],
               "reasoning": "سه سال تجربه پایتون کمتر از پنج سال است."}
    met = {"criterion_id": "c2", "verdict": "met", "evidence_lines": [4],
           "reasoning": "برای پیگیری سفارش‌ها کوئری SQL نوشته است."}
    contrast(EVIDENCE, "fa", {"criteria": [partial, met]},
             {"criteria": [partial, met | {"evidence_lines": [6]}]}, "direct_citations")
    first = {"text": "SQL queries were correct.", "refs": ["sc1"]}
    second = {"text": "The candidate could not run a Docker container.", "refs": ["sc2"]}
    contrast(DEBRIEF, "en", {"sentences": [first, second]},
             {"sentences": [first | {"refs": ["sc2"]}, second | {"refs": ["sc1"]}]}, "attribution")
    post = "انباردار در تبریز، حضوری\n• شمارش موجودی\n• بسته‌بندی سفارش‌ها\n• ثبت رسیدها"
    contrast(CHANNEL, "fa", {"text": post}, {"text": post + "\nناهار رایگان"}, "no_unapproved_claims")
    invite = {
        "subject": "Interview for the accountant role",
        "body": (
            "Hello Mina, thank you for applying for the accountant role at Nava. We would like to invite "
            "you to an interview. Please use {schedule_link} to choose a time that works for you. "
            "We look forward to hearing more about your work and answering your questions."
        ),
    }
    contrast(INVITE, "en", invite, invite | {"body": invite["body"].replace("{schedule_link}", "{portal_link}")},
             "exact_link")
    message = (
        "مینای عزیز، از زمانی که برای درخواست شغل حسابدار در نوا صرف کردید سپاسگزاریم. "
        "پس از بررسی درخواست شما تصمیم گرفتیم روند بررسی این درخواست را ادامه ندهیم. "
        "اگر مایل هستید یکی از همکاران ما تصمیم را دوباره بررسی کند، به همین پیام پاسخ دهید. "
        "برای زمانی که به ما اختصاص دادید ارزش قائلیم و در ادامه مسیر حرفه‌ای برای شما آرزوی موفقیت داریم."
    )
    contrast(DECLINE, "fa", {"body": message}, {"body": message.replace("پاسخ دهید", "اشاره کنید")},
             "reply_for_review")
    criteria = [
        {"text": t, "kind": "must", "weight": 2, "skill_ref": skill}
        for skill, t in (("python", "Build services in Python"), ("sql", "Write SQL queries"),
                         ("linux", "Maintain Linux servers"))
    ]
    nice = {"text": "Experience using Docker", "kind": "nice", "weight": 1, "skill_ref": "docker"}
    suggestions = {"criteria": [*criteria, nice], "knockouts": []}
    contrast(CRITERIA, "en", suggestions,
             suggestions | {"criteria": [*criteria, nice | {"kind": "must", "weight": 2}]}, "priority")
    plan = [
        {"day": i, "focus_en": en, "focus_fa": fa}
        for i, (en, fa) in enumerate([
            ("Meet the quality team", "آشنایی با تیم کیفیت"),
            ("Review test cases", "مرور موارد آزمون"),
            ("Discuss a sample bug", "گفتگو درباره یک خطای نمونه"),
            ("File a sample bug report", "ثبت یک گزارش نمونه از خطای نرم‌افزار"),
            ("Review the week together", "مرور هفته با هم"),
        ], 1)
    ]
    kit = {"message_en": "Welcome Sara, we are glad to have you on the quality team.",
           "message_fa": "سلام سارا، به تیم کیفیت خوش آمدید.", "first_week": plan,
           "buddy_tips": ["Show Sara how to report a bug."]}
    wrong = [*plan[:3], plan[3] | {"focus_fa": "گفتگو با تیم کیفیت"}, plan[4]]
    contrast(WELCOME, "en", kit, kit | {"first_week": wrong}, "bug_report")
    assert covered == set(LIMITS)

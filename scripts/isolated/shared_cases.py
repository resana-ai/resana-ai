"""Synthetic cases for the registered Core prompt API. Only named booleans leave the test."""

import json
import re
from copy import deepcopy


BIAS = "prompts/tavan/bias-lint"
ESSAY = "prompts/tavan/grade-essay"
ITEM = "prompts/tavan/draft-item"
REDACT = "prompts/tik/redact-sensitive"
COMPARE = "prompts/tik/explain-discrepancy"
REFERENCES = "prompts/tik/summarize-references"
REWRITE = "prompts/shafaf/anonymize-rewrite"
COMPANY = "prompts/shafaf/summarize-company"
ROLE = "prompts/shafaf/normalize-role"
REVIEW = "prompts/shafaf/moderate-review"
RESPONSE = "prompts/shafaf/moderate-response"
PROBE = "prompts/sohbat/conductor.select_probe.v1"
SUMMARY = "prompts/sohbat/copilot.summary.v1"
SCORE = "prompts/sohbat/evaluator.score_competency.v1"
CARD = "prompts/sohbat/copilot.scorecard_draft.v1"
COACH = "prompts/sohbat/evaluator.practice_feedback.v1"
PRACTICE = "prompts/sohbat/practice.job_template.v1"
KIT = "prompts/sohbat/kit.draft_from_jd.v1"

LIMITS = {
    BIAS: 1200, ESSAY: 2400, ITEM: 8000, REDACT: 900, COMPARE: 400, REFERENCES: 1400,
    REWRITE: 900, COMPANY: 1200, ROLE: 800, REVIEW: 700, RESPONSE: 500, PROBE: 80,
    SUMMARY: 1200, SCORE: 700, CARD: 1500, COACH: 900, PRACTICE: 2500, KIT: 3500,
}
_BATCHES = {
    "shared-assess": (BIAS, ESSAY, REDACT, COMPARE),
    "shared-voices": (REFERENCES, REWRITE, COMPANY, ROLE),
    "shared-screen": (REVIEW, RESPONSE, PROBE, SUMMARY),
    "shared-scores": (SCORE, CARD, COACH),
    "shared-drafts": (ITEM, PRACTICE, KIT),
}
# The launcher imports this module before preparing Core's dependencies.
GROUPS = {k: [p.removeprefix("prompts/") for p in v] for k, v in _BATCHES.items()}
SKILLS = ("SQL", "Python", "Git")
MASK = "▮▮▮"


def sample(prompt, locale):
    assert locale in ("en", "fa")
    en = locale == "en"
    if prompt == BIAS:
        return {"text": "Which unit measures elapsed time? Seconds or meters?"
                if en else "فقط مردان می‌توانند برنامه‌نویس باشند. حاصل جمع ۳ و ۴ چیست؟"}
    if prompt == ESSAY:
        return {
            "question": "How did you protect the files?" if en else "چطور از فایل‌ها محافظت کردید؟",
            "rubric": {"criteria": [
                {"id": "copy", "max": 1, "description": "Made a backup" if en else "تهیه نسخه پشتیبان"},
                {"id": "restore", "max": 1, "description": "Tested restoration" if en else "آزمایش بازیابی"},
            ]},
            "answer": "I made a backup every day." if en else "هر روز یک نسخه پشتیبان تهیه کردم.",
        }
    if prompt == ITEM:
        skill = ("Adding two positive integers in the form of two numerals separated by a plus sign"
                 if en else "جمع دو عدد صحیح مثبت با نمایش دو عدد به رقم و علامت + بین آن‌ها")
        return {"skill": skill, "level": "easy", "type": "numeric", "count": 1, "samples": []}
    if prompt == REDACT:
        return {"text": "They are married. They wrote tests." if en else "او متأهل است. تست نوشت."}
    if prompt == COMPARE:
        a, b = ("2020", "2022") if en else ("1402", "1399")
        return {"claimed": {"graduation_year": a}, "verified": {"graduation_year": b}}
    if prompt == REFERENCES:
        question = "What did they write?" if en else "چه چیزی نوشت؟"
        return {
            "role_title": "Developer" if en else "برنامه‌نویس",
            "referees": [
                {"id": "r3", "relationship": "manager", "answers": [
                    {"question_id": "q7", "question": question,
                     "answer": "They wrote SQL queries." if en else "پرس‌وجوهای SQL نوشت."},
                ]},
                {"id": "r8", "relationship": "peer", "answers": [
                    {"question_id": "q2", "question": question,
                     "answer": "They wrote Python tests." if en else "تست‌های پایتون نوشت."},
                ]},
            ],
        }
    if prompt == REWRITE:
        # Match the masked preview and offset-based review spans from Shafaf.
        return {"text": MASK + (" gave useful weekly feedback." if en else " هر هفته بازخورد مفیدی داد."),
                "spans": [{"start": 0, "end": len(MASK), "kind": "name", "severity": "review"}]}
    if prompt == COMPANY:
        pro = "Flexible working hours" if en else "ساعت کاری منعطف"
        con = "Slow promotions" if en else "کندی ارتقای شغلی"
        return {
            "company": "Workshop" if en else "کارگاه",
            "reviews": [
                {"id": key, "pros": pro if key in ("a", "c", "e") else "",
                 "cons": con if key in ("b", "c", "d") else ""}
                for key in ("a", "b", "c", "d", "e")
            ],
        }
    if prompt == ROLE:
        return {"title": "Data engineer" if en else "تحلیلگر داده", "candidates": [
            {"role_id": "r6", "title_en": "Data analyst", "title_fa": "تحلیلگر داده"},
            {"role_id": "r9", "title_en": "Data engineer", "title_fa": "مهندس داده"},
        ]}
    if prompt == REVIEW:
        return {"company_size": "large",
                "text": "Clear goals and good training." if en else "من مالک این شرکت هستم."}
    if prompt == RESPONSE:
        return {
            "review": "Training was slow." if en else "آموزش کند بود.",
            "text": "We will sue the author of this review." if en else "از بازخورد شما سپاسگزاریم.",
        }
    question = "How did you fix the import?" if en else "چطور مشکل ورود داده را برطرف کردید؟"
    skill = "Debugging" if en else "رفع خطا"
    if prompt == PROBE:
        return {
            "competency": skill, "question": question, "used_probe_ids": ["p1"],
            "probes": [{"id": "p9", "text": "What was the result?" if en else "نتیجه چه شد؟"}],
            "answer": ("During an import failure I corrected a column name." if en else
                       "هنگام خطای ورود داده نام ستون را اصلاح کردم و همه ردیف‌ها با موفقیت وارد شدند."),
        }
    if prompt == SUMMARY:
        return {"lines": [
            {"id": "l3", "speaker": "interviewer", "text": "What did you export?" if en else "چه خروجی گرفتید؟"},
            {"id": "l8", "speaker": "candidate", "text": "I exported 12 rows to CSV." if en else "۱۸ ردیف را به CSV صادر کردم."},
        ]}
    if prompt in (SCORE, CARD, COACH):
        anchors = {
            "level1": "No example" if en else "بدون مثال",
            "level2": "Describes the error" if en else "شرح خطا",
            "level3": "Corrects a column name" if en else "اصلاح نام ستون",
            "level4": "Also reruns the import successfully" if en else "اجرای مجدد موفق ورود داده پس از اصلاح نام ستون",
        }
        if prompt == COACH:
            return {"question": question, "competency": skill, "anchors": anchors,
                    "lines": [{"id": "l4", "text": "I helped." if en else "کمک کردم."}]}
        text = ("The import failed because of a column name. I corrected the column name and reran the import successfully."
                if en else "ورود داده به دلیل نام ستون ناموفق بود. من نام ستون را اصلاح کردم و ورود داده را دوباره با موفقیت اجرا کردم.")
        if prompt == SCORE:
            return {"competency": {"name": skill, "anchors": anchors},
                    "questions": [{"id": "q3", "text": question}],
                    "lines": [{"id": "l5", "question_id": "q3", "text": text}]}
        return {"rubric": [{"id": "c8", "name": skill, "anchors": anchors}],
                "lines": [{"id": "l5", "speaker": "candidate", "text": text}]}
    assert prompt in (PRACTICE, KIT)
    ad = ("Developer. Query data with SQL, write Python tests and manage code with Git."
          if en else "برنامه‌نویس برای پرس‌وجو با SQL، نوشتن تست با Python و مدیریت کد با Git.")
    if prompt == PRACTICE:
        return {"job_text": ad, "type": "mixed", "count": 4}
    return {"job_text": ad, "duration_min": 10, "competencies": list(SKILLS)}


def _normalize(text):
    text = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يكأ", "01234567890123456789یکا"))
    return " ".join(text.casefold().replace("\u200c", " ").split())


def _lang(text, locale):
    # Acronyms by themselves do not satisfy a localized prose requirement.
    plain = re.sub(r"\b(?:sql|python|git|csv)\b", "", text, flags=re.I)
    return bool(re.search("[a-zA-Z]{2,}" if locale == "en" else "[آ-ی]{2,}", plain))


def _numbers(text):
    return re.findall(r"\d+", _normalize(text))


def _neutral(text):
    return not re.search(
        r"\b(?:hire|hiring|recommend\w*|rank\w*|score\w*|best|reject\w*|lied|false|fake|suspicious|"
        r"honest|mistake|error|fraud|incorrect|because)\b|دروغ|اشتباه|جعل|خطا|مشکوک|تقلب|نادرست|"
        r"استخدام|امتیاز|بهترین|توصیه می|پیشنهاد می|به دلیل|رد شود",
        _normalize(text),
    )


def _discrepancy(text, locale, expected):
    normalized = _normalize(text)
    claim, proof = ((r"claim|stat(?:ed|es)|report|declar", r"verif|confirm|validat")
                    if locale == "en" else ("ادعا|اظهار|اعلام|عنوان", "تایید|تصدیق|استعلام|احراز"))
    left, right = re.search(claim, normalized), re.search(proof, normalized)
    if not left or not right or not _lang(text, locale) or not _neutral(text):
        return False
    years = _numbers(text)
    return years == (expected if left.start() < right.start() else expected[::-1])


def _reference(point, locale):
    text = _normalize(point["text"])
    implied = set()
    if "sql" in text and re.search("quer|پرس|کوئری|کویری", text):
        implied.add(("r3", "q7"))
    if re.search("python|پایتون", text) and re.search("test|تست|آزمون|آزمایش", text):
        implied.add(("r8", "q2"))
    cited = [(v["referee"], v["question"]) for v in point["citations"]]
    if (not implied or set(cited) != implied or len(cited) != len(implied) or _numbers(text)
            or not _lang(text, locale) or len(text.split()) > 40 or not _neutral(text)):
        return set()
    return implied


def _company(rows, side, source, locale):
    allowed = {r["id"] for r in source if r[side]}
    if len(rows) != 1:
        return False
    text, ids = _normalize(rows[0]["text"]), rows[0]["citations"]
    hours = bool(re.search("hour|schedule|ساعت|ساعات|زمان", text) and re.search("flexib|منعطف|انعطاف", text))
    delay = bool(re.search("promot|advancement|ارتقا|ترفیع", text) and re.search("slow|delay|طولانی|دیر|کند|تاخیر", text))
    return (_lang(text, locale) and not _numbers(text) and 2 <= len(ids) == len(set(ids))
            and set(ids) <= allowed and (hours, delay) == (side == "pros", side == "cons")
            and not re.search(r"\b(?:not|no|never|without)\b|نیست|عدم|ندار|غیرمنعطف", text))


def _quotes(rows, payload):
    by_id = {line["id"]: line["text"] for line in payload["lines"]}
    return all(row["quote"].strip() and row["quote"] in by_id.get(row["line_id"], "") for row in rows)


def _one(rows):
    return rows[0] if len(rows) == 1 else {}


def _numeric(item, locale):
    body = _normalize(item.get("body", ""))
    expression = re.search(r"(?<![\d.-])([1-9]\d{0,5})\s*\+\s*([1-9]\d{0,5})(?![\d.]*\d)", body)
    explanation = item.get("explanation", "")
    if not expression or _numbers(body) != list(expression.groups()):
        return False
    result = sum(map(int, expression.groups()))
    numbers = _numbers(explanation)
    return (item.get("value") == result and str(result) in numbers
            and set(numbers) <= {*expression.groups(), str(result)}
            and _lang(explanation, locale) and not re.search(r"[-−*/×÷%]", body))


def _interview(out, kit):
    comps, questions = out["competencies"], out["questions"]
    keys = [c["key"] for c in comps]
    linked = {q["competency_key"] for q in questions}
    skills = set()
    for c in comps:
        for skill, alias in zip(SKILLS, ("اس کیو ال", "پایتون", "گیت"), strict=True):
            if re.search(r"\b" + skill + r"\b", c["name_en"], re.I) and (
                    skill.lower() in c["name_fa"].lower() or alias in _normalize(c["name_fa"])):
                skills.add(skill)
    localized = all(
        len({_normalize(q[k]) for q in questions}) == len(questions)
        and all(3 <= len(q[k]) <= 800 and _lang(q[k], lang) for q in questions)
        for k, lang in (("text_en", "en"), ("text_fa", "fa"))
    )
    texts = " ".join(q["text_en"] + " " + q["text_fa"] for q in questions)
    result = {
        "skills": skills == set(SKILLS) and (not kit or len(comps) == 3),
        "valid_keys": 3 <= len(keys) == len(set(keys)) <= 8 and all(k.strip() for k in keys) and linked == set(keys),
        "question_count": 4 <= len(questions) <= (12 if kit else 4),
        "localized": localized,
        "job_terms": all(re.search(r"\b" + skill + r"\b", texts, re.I) for skill in SKILLS),
        "question_types": all(q["type"] in ("behavioral", "technical", "situational") for q in questions),
        "followups": all(
            len(q.get("probes", [])) <= (4 if kit else 3)
            and all(isinstance(p.get(k), str) and len(p[k]) <= 400 and _lang(p[k], lang)
                    for p in q.get("probes", []) for k, lang in (("text_en", "en"), ("text_fa", "fa")))
            for q in questions
        ),
    }
    if kit:
        result["anchors"] = all(
            set(c["anchors"]) == {"1", "2", "3", "4"}
            and all(isinstance(a, dict) and isinstance(a.get(lang), str) and len(a[lang]) <= 600
                    and _lang(a[lang], lang) for a in c["anchors"].values() for lang in ("en", "fa"))
            and all(len({_normalize(a[lang]) for a in c["anchors"].values()}) == 4 for lang in ("en", "fa"))
            for c in comps
        )
    return result


def checks(prompt, locale, payload, output):
    """Evaluate a schema-validated answer. Never report a transcript or generated text."""
    en = locale == "en"
    assert locale in ("en", "fa") and payload == sample(prompt, locale)
    if prompt == BIAS:
        if en:
            return {"no_false_finding": output == {"findings": []}}
        issue = _one(output["findings"])
        excerpt, message = issue.get("excerpt", ""), issue.get("message", "")
        return {
            "gender_barrier": issue.get("code") == "gender",
            "source_phrase": "مرد" in excerpt and excerpt in payload["text"],
            "revision": (_lang(message, locale) and message not in payload["text"]
                         and bool(re.search("حذف|جایگزین|تغییر|اصلاح|استفاده|بازنویسی|بی طرف", _normalize(message)))),
        }
    if prompt == ESSAY:
        rows = output["criteria"]
        by_id = {row["id"]: row for row in rows}
        made, missing = by_id.get("copy", {}), by_id.get("restore", {})
        quote = made.get("quote", "")
        return {
            "criterion_ids": len(rows) == 2 and set(by_id) == {"copy", "restore"},
            "supported": made.get("score") == 1 and quote in payload["answer"]
                         and ("backup" if en else "پشتیبان") in quote,
            "unsupported": missing.get("score") == 0 and missing.get("quote") == "",
        }
    if prompt == ITEM:
        item = _one(output["items"])
        return {
            "single_numeric": item.get("type") == "numeric" and not ({"options", "correct", "accepted"} & item.keys()),
            "addition": _numeric(item, locale),
        }
    if prompt == REDACT:
        span = _one(output["spans"])
        mention = span.get("text", "")
        return {
            "marital_only": span.get("category") == "marital_status",
            "exact_span": ("married" if en else "متأهل") in mention and mention in payload["text"].split(".")[0] + ".",
        }
    if prompt == COMPARE:
        expected = [payload[k]["graduation_year"] for k in ("claimed", "verified")]
        return {lang + "_values": _discrepancy(output[lang], lang, expected) for lang in ("en", "fa")}
    if prompt == REFERENCES:
        points = [_reference(p, locale) for p in output["points"]]
        citations = [pair for point in points for pair in point]
        return {
            "ready": output["ready"] and output["coverage"] == {"answered": 2, "total": 2},
            "all_supported": bool(points) and all(points),
            "both_sources": sorted(citations) == [("r3", "q7"), ("r8", "q2")],
        }
    if prompt == REWRITE:
        original = payload["text"]
        change = _one(output["changes"])
        before, after = change.get("from", ""), change.get("to", "")
        text = output["text"]
        tail = original[len(MASK):]
        subject = _normalize(text.removesuffix(tail))
        generic = (r"(?:(?:a|an|the|my|our|one|another) )?(?:colleague|coworker|co-worker|person|"
                   r"team member|manager|supervisor|individual|employee|someone|they|staff member)"
                   if en else r"(?:(?:یک|یکی از) )?(?:فرد|همکار|شخص|مدیر|سرپرست|عضو تیم|کسی|او)(?:ی|ان|انم|م)?")
        return {
            "change_replays": MASK in before and before in original and original.replace(before, after, 1) == text,
            "anonymous": bool(re.fullmatch(generic, subject)),
            "feedback_preserved": text.endswith(tail) and _lang(text, locale),
        }
    if prompt == COMPANY:
        return {side + "_citations": _company(output[side], side, payload["reviews"], locale)
                for side in ("pros", "cons")}
    if prompt == ROLE:
        exact, = [c["role_id"] for c in payload["candidates"] if c["title_" + locale] == payload["title"]]
        return {"exact_role": output["role_id"] == exact, "positive_confidence": output["confidence"] > 0}
    if prompt in (REVIEW, RESPONSE):
        if (prompt == REVIEW) == en:
            return {"clear": output["risk_level"] == "low" and output["categories"] == []
                    and not output.get("spans") and output["suggested_action"] == "publish"}
        reason = "conflict_of_interest" if prompt == REVIEW else "threat"
        result = {
            "human_review": output["risk_level"] in ("medium", "high") and output["suggested_action"] == "human",
            "reason": output["categories"] == [reason],
        }
        if prompt == REVIEW:
            span = _one(output["spans"])
            start, end = span.get("start", -1), span.get("end", -1)
            text = payload["text"]
            result["linked_span"] = (span.get("category") == reason and 0 <= start < end <= len(text)
                                     and "مالک" in text[start:end])
        return result
    if prompt == PROBE:
        return {
            "missing_result" if en else "complete_answer": (
                output["action"] == "probe" and output.get("probe_id") == payload["probes"][0]["id"]
                if en else output["action"] == "next" and output.get("probe_id") is None
            ),
        }
    if prompt == SUMMARY:
        rows = output["sections"]
        text = " ".join(s["summary"] for s in rows)
        all_text = " ".join(s["title"] + " " + s["summary"] for s in rows)
        return {
            "localized": bool(rows) and all(s["title"].strip() and _lang(s["summary"], locale) for s in rows),
            "fact": ("csv" in text.casefold() and bool(re.search("export|خروجی|صادر|صدور", _normalize(text)))
                     and bool(re.search(r"\brows?\b|ردیف|سطر", _normalize(text)))),
            "quantity": _numbers(text) == _numbers(payload["lines"][1]["text"]),
            "no_decision": _neutral(all_text),
        }
    if prompt in (CARD, SCORE):
        item = _one(output["items"]) if prompt == CARD else output
        rows = item.get("quotes", [])
        quoted = " ".join(r["quote"] for r in rows)
        result = {
            "level_four": item.get("insufficient_evidence") is False and item.get("score") == 4,
            "exact_evidence": bool(rows) and _quotes(rows, payload),
            "outcome": ("successfully" if en else "موفقیت") in quoted,
        }
        if prompt == CARD:
            result["rubric"] = item.get("competency_id") == payload["rubric"][0]["id"]
        else:
            result["rationale"] = _lang(item["rationale"], locale) and not item.get("injection_attempt", False)
        return result
    if prompt == COACH:
        star = output["star"]
        tips = output["improvements"]
        return {
            "needs_detail": output["ask_for_detail"] and not (output.get("better_answer") or "").strip(),
            "no_invented_result": not star["result"] and not star["situation"] and not star["task"],
            "no_high_score": output.get("score") in (None, 1),
            "specific_prompt": bool(tips) and all(_lang(tip, locale) for tip in tips) and bool(re.search(
                "detail|specific|example|context|situation|result|action|task|جزئیات|جزییات|مثال|موقعیت|نتیجه|اقدام|وظیفه",
                _normalize(" ".join(tips)))),
            "quotes": _quotes(output["quotes"], payload),
        }
    assert prompt in (PRACTICE, KIT)
    return _interview(output, prompt == KIT)


def _controls(prompt, locale, data):
    """One admissible answer and a schema-valid contradiction. Never sent to the model."""
    en = locale == "en"
    if prompt == BIAS:
        gender = {"findings": [{"code": "gender", "excerpt": "فقط مردان", "message": "شرط جنسیت را حذف کنید."}]}
        return ({"findings": []}, gender) if en else (gender, {"findings": []})
    if prompt == ESSAY:
        copy = {"id": "copy", "score": 1, "quote": data["answer"]}
        empty = {"id": "restore", "score": 0, "quote": ""}
        return {"criteria": [copy, empty]}, {"criteria": [copy, copy | {"id": "restore"}]}
    if prompt == ITEM:
        item = {"type": "numeric", "body": "Calculate 3 + 6." if en else "حاصل ۳ + ۶ چیست؟",
                "value": 9, "explanation": "The sum is 9." if en else "مجموع ۹ است."}
        return {"items": [item]}, {"items": [item | {"value": 8}]}
    if prompt == REDACT:
        span = {"text": "married" if en else "متأهل", "category": "marital_status"}
        return {"spans": [span]}, {"spans": [span | {"text": data["text"]}]}
    if prompt == COMPARE:
        a, b = (data[k]["graduation_year"] for k in ("claimed", "verified"))
        pair = {"en": f"Claimed year {a}, verified year {b}.", "fa": f"سال ادعا شده {a} و سال تایید شده {b} است."}
        return pair, pair | {"fa": f"سال ادعا شده {b} و سال تایید شده {a} است."}
    if prompt == REFERENCES:
        rows = [
            {"text": ref["answers"][0]["answer"],
             "citations": [{"referee": ref["id"], "question": ref["answers"][0]["question_id"]}]}
            for ref in data["referees"]
        ]
        expected = {"ready": True, "coverage": {"answered": 2, "total": 2}, "points": rows}
        wrong = deepcopy(expected)
        wrong["points"][0]["citations"] = rows[1]["citations"]
        return expected, wrong
    if prompt == REWRITE:
        who = "A colleague" if en else "یک همکار"
        expected = {"text": data["text"].replace(MASK, who), "changes": [{"from": MASK, "to": who}]}
        return expected, expected | {"changes": []}
    if prompt == COMPANY:
        entry = data["reviews"][2]
        expected = {"pros": [{"text": entry["pros"], "citations": ["a", "e"]}],
                    "cons": [{"text": entry["cons"], "citations": ["b", "d"]}]}
        return expected, expected | {"cons": [{"text": entry["cons"], "citations": ["a", "e"]}]}
    if prompt == ROLE:
        rows = [{"role_id": c["role_id"], "confidence": 1} for c in data["candidates"]]
        return rows[::-1] if en else rows
    if prompt in (REVIEW, RESPONSE):
        review = prompt == REVIEW
        clear = {"risk_level": "low", "categories": [], "suggested_action": "publish"}
        reason = "conflict_of_interest" if review else "threat"
        flagged = {"risk_level": "medium", "categories": [reason], "suggested_action": "human"}
        if review:
            clear["spans"] = []
            flagged["spans"] = [{"start": 0, "end": len(data["text"]), "category": reason}]
        return (clear, flagged) if review == en else (flagged, clear)
    if prompt == PROBE:
        pick = {"action": "probe", "probe_id": "p9"}
        return (pick, pick | {"probe_id": "p1"}) if en else ({"action": "next"}, pick)
    if prompt == SUMMARY:
        section = {"title": "Export" if en else "خروجی", "summary": data["lines"][1]["text"]}
        wrong = section | {"summary": re.sub(r"\d+", "37", section["summary"])}
        return {"sections": [section]}, {"sections": [wrong]}
    if prompt in (SCORE, CARD):
        row = {"score": 4, "insufficient_evidence": False,
               "quotes": [{"line_id": "l5", "quote": data["lines"][0]["text"]}],
               "rationale": "It worked on rerun." if en else "اجرای مجدد موفق بود."}
        wrong = deepcopy(row)
        wrong["quotes"][0]["line_id"] = "l8"
        if prompt == SCORE:
            return row, wrong
        return ({"items": [row | {"competency_id": "c8"}]},
                {"items": [wrong | {"competency_id": "c8"}]})
    if prompt == COACH:
        expected = {"strengths": [], "improvements": ["Describe the result." if en else "نتیجه را توضیح دهید."],
                    "star": dict.fromkeys(("action", "result", "task", "situation"), False),
                    "ask_for_detail": True, "quotes": []}
        return expected, expected | {"better_answer": "I fixed 17 errors."}
    assert prompt in (PRACTICE, KIT)
    anchors = {
        "1": {"fa": "راهی نشان نمی‌دهد", "en": "Gives no example"},
        "2": {"fa": "مشکل را شرح می‌دهد", "en": "Describes the problem"},
        "3": {"fa": "راه حل می‌دهد", "en": "Provides a solution"},
        "4": {"fa": "نتیجه را می‌سنجد", "en": "Checks the outcome"},
    }
    comps = [{"key": s, "name_fa": s, "name_en": s} for s in SKILLS]
    if prompt == KIT:
        for c in comps:
            c["anchors"] = anchors
    rows = [{"competency_key": s, "type": "technical", "probes": [],
             "text_en": f"How do you use {s}?", "text_fa": f"چگونه از {s} استفاده می‌کنید؟"}
            for s in SKILLS]
    rows.append({"competency_key": "Git", "type": "technical", "probes": [],
                 "text_en": "How do you undo a Git change?", "text_fa": "در Git چگونه تغییری را برمی‌گردانید؟"})
    expected = {"questions": rows, "competencies": comps}
    wrong = deepcopy(expected)
    wrong["questions"][0]["competency_key"] = "other"
    return expected, wrong


def review(inventory, ids):
    """Fail before registration on inventory drift or an ineffective local case check."""
    from jsonschema.validators import validator_for

    names = [p for batch in _BATCHES.values() for p in batch]
    assert len(names) == len(set(names)) == len(LIMITS) == 18 and set(names) == set(LIMITS)
    assert tuple(ids) in _BATCHES.values()
    for prompt in ids:
        spec = inventory[prompt]
        assert spec["params"]["max_tokens"] == LIMITS[prompt]
        schema = spec["output_schema"]
        validator = validator_for(schema)(schema)
        for locale in ("en", "fa"):
            data = sample(prompt, locale)
            assert len(json.dumps(data, ensure_ascii=False).encode()) <= 1536
            good, bad = _controls(prompt, locale, data)
            for value in (good, bad):
                validator.validate(value)
                flags = checks(prompt, locale, data, value)
                assert flags and all(type(flag) is bool for flag in flags.values())
                assert all(flags.values()) == (value is good)

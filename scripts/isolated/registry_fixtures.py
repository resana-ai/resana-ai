"""Small, synthetic requests for each registered Hire and Shared prompt."""

CLIENT = {"shafaf": "shafaf", "tik": "tik", "kadr": "kadr"}
TRIALS = {
    "fori/ad_polish": {
        "text": "Cashier, North branch, 09:00 to 16:00. Do not pay money.",
        "fields": {"title": "Cashier", "branch": "North"},
    },
    "moaref/share_message": {
        "title": "Data Analyst",
        "company": "Sandbox Labs",
        "city": "Tehran",
        "remote": True,
        "department": "Data",
        "summary": "Build internal dashboards.",
    },
    "pazira/handbook_answer": {
        "company": "Sandbox Labs",
        "question": "Where is the parking card?",
        "passages": [{"title": "Parking", "text": "The parking card is at the basement desk."}],
    },
    "ahanroba/reply_classifier": {"text": "Please remove me from future outreach."},
    "tavan/bias-lint": {"text": "Calculate 2 + 3."},
    "tavan/draft-item": {
        "skill": "python",
        "level": "easy",
        "type": "mcq_single",
        "count": 1,
        "samples": [],
    },
    "tavan/suggest-components": {
        "job_text": "Write Python functions",
        "skills": ["python"],
        "tests": [{"id": "py1", "title": "Python", "skill": "python"}],
    },
    "tavan/grade-essay": {
        "question": "Why use version control?",
        "rubric": {"criteria": [{"id": "history", "max": 2, "description": "Explains history"}]},
        "answer": "It records a history of changes.",
    },
    "kadr/inclusive_check": {"text": "Hiring a cashier, men only."},
    "niroo/candidate_faq": {
        "facts": {"role": "Barista", "city": "Tehran", "insurance": True},
        "question": "Does it include insurance?",
    },
    "shafaf/extract-ad-salary": {"text": "حقوق ماهانه ۲۰ تا ۲۴ میلیون تومان"},
    "tik/explain-discrepancy": {
        "claimed": {"title": "مدیر محصول"},
        "verified": {"title": "کارشناس ارشد محصول"},
    },
    "sohbat/kit.lint_fairness.v1": {
        "role": "Software engineer",
        "questions": [{"id": "q1", "text": "Are you married?"}],
    },
}


# Synthetic records. Do not issue invites or employee decisions in this suite.
ROLE = "Python engineer"
POST = "Develop Python reports in Tehran. Maintain data pipelines."
ITEMS = [{"id": "a", "text": "Python"}, {"id": "b", "text": "SQL"}]
SORT = {"instruction": "Label Python as backend.", "items": ITEMS, "labels": ["backend", "other"]}
LINES = [
    {
        "id": "a",
        "question_id": "q",
        "speaker": "candidate",
        "text": "I fixed a data import by checking the input headers. Errors fell to zero.",
    }
]
QUESTION = "Tell me about resolving a data error."
RUBRIC = {
    "name": "Debugging",
    "id": "d",
    "anchors": {
        "1": "No example",
        "2": "Mentions issue",
        "3": "Diagnoses error",
        "4": "Confirms result",
    },
}
CONTEXT = {
    "instruction": "Summarize active projects",
    "context": {"active": 1},
    "actions": [],
    "labels": [],
    "items": ITEMS,
}
TRIALS.update(
    {
        "tik/match-employer-name": {"a": "Lab North", "b": "Lab North"},
        "ahanroba/ooo_date_extractor": {"text": "I will be back on 2030-06-03."},
        "niroo/owner_command": {"message": "List my projects", "in_intake": False},
        "moaref/campaign_announcement": {
            "name": "Winter",
            "starts": "2030-01-02",
            "ends": "2030-02-20",
            "reward_change": "10% increase",
            "tone": "friendly",
            "jobs": [ROLE],
        },
        "kadr/criteria_suggester": {"title": ROLE, "text": POST},
        "sohbat/conductor.select_probe.v1": {
            "question": QUESTION,
            "competency": "Debugging",
            "used_probe_ids": [],
            "probes": [{"id": "q2", "text": "What was the outcome?"}],
            "answer": "I fixed a data import by cleaning the input.",
        },
        "shafaf/normalize-role": {
            "title": ROLE,
            "candidates": [{"role_id": "eng", "title_fa": "مهندس نرم‌افزار", "title_en": ROLE}],
        },
        "pazira/welcome_kit": {
            "first_name": "Sample",
            "role": ROLE,
            "team": "Reports",
            "start_date": "2030-01-02",
            "tasks": ["Meet the team"],
        },
        "ahanroba/column_mapper": {"headers": ["role", "city"], "sample_rows": [[ROLE, "Tehran"]]},
        "ahanroba/candidate_assessor": {
            "candidate": {"headline": ROLE, "skills": ["Python"]},
            "requirements": ["Python"],
        },
        "ahanroba/item_sorter": SORT,
        "ahanroba/mission_planner": {
            "brief": POST,
            "must_have": ["Python"],
            "nice_to_have": ["SQL"],
            "city": "Tehran",
            "language": "en",
        },
        "ahanroba/page_assistant": CONTEXT,
        "ahanroba/personalizer": {"facts": {"headline": ROLE, "skills": ["Python"]}},
        "ahanroba/query_parser": {
            "query": "Python engineers in Tehran",
            "vocabulary": {
                "roles": ["engineer"],
                "seniority": ["senior"],
                "cities": ["Tehran"],
                "industries": ["software"],
            },
        },
        "ahanroba/result_explainer": {
            "filters": {"city": "Tehran"},
            "record": {"city": "Tehran", "headline": ROLE},
        },
        "ahanroba/template_linter": {"text": "We require men only."},
        "kadr/debrief_summary": {
            "scorecards": [
                {
                    "id": "sc1",
                    "recommendation": "yes",
                    "attributes": [{"name": "Debugging", "rating": 3}],
                    "notes": "Debugged an import.",
                }
            ]
        },
        "kadr/rejection_drafter": {
            "job_title": ROLE,
            "first_name": "Sample",
            "company": "Test",
            "stage": "review",
            "tone": "warm",
        },
        "kadr/evidence_extractor": {
            "criteria": [{"criterion_id": "py", "kind": "must", "text": "Python"}],
            "lines": [{"n": 1, "text": "I develop Python reports."}],
        },
        "kadr/channel_adapter": {
            "channel": "telegram",
            "locale": "en",
            "title_en": ROLE,
            "title": ROLE,
            "city": "Tehran",
            "remote_type": "onsite",
            "salary": None,
            "description_en": POST,
            "limit": 400,
        },
        "kadr/job_brief": {
            "title": ROLE,
            "lines": (
                "1. Maintain Python pipelines.\n"
                "2. SQL is mandatory.\n"
                "3. Experience with Docker is optional.\n"
                "4. The work is based in Tehran."
            ),
        },
        "kadr/job_writer": {
            "title": ROLE,
            "city": "Tehran",
            "remote_type": "onsite",
            "employment_type": "full_time",
            "languages": ["en"],
            "raw_text": POST,
        },
        "kadr/message_drafter": {
            "kind": "reply",
            "first_name": "Sample",
            "job_title": ROLE,
            "company": "Test",
            "notes": "Thank the applicant for replying.",
        },
        "niroo/item_sorter": SORT,
        "niroo/screening_answer": {"question": "Do you know SQL?", "type": "bool", "answer": "Yes"},
        "niroo/intake": {"message": "I need two cashiers in Tehran. Start this week."},
        "niroo/availability": {"text": "Mondays from 10:00 to 13:00."},
        "niroo/page_assistant": CONTEXT,
        "niroo/ad_writer": {"role_title": ROLE, "city": "Tehran", "headcount": 1, "language": "en"},
        "niroo/cv_reader": {
            "text": "I worked for two years as a Python engineer. I use Python and SQL."
        },
        "shafaf/moderate-review": {
            "company_size": "large",
            "text": "Friendly team and unclear goals.",
        },
        "shafaf/moderate-response": {
            "review": "Good teamwork.",
            "text": "Thanks for the feedback.",
        },
        "shafaf/anonymize-rewrite": {"text": "Our director Sam was helpful.", "spans": ["Sam"]},
        "shafaf/summarize-company": {
            "company": "Test",
            "reviews": [
                {"id": str(i), "pros": "Good team", "cons": "Slow reviews"} for i in range(1, 5)
            ],
        },
        "sohbat/evaluator.score_competency.v1": {
            "competency": RUBRIC,
            "questions": [{"id": "q", "text": QUESTION}],
            "lines": LINES,
        },
        "sohbat/copilot.scorecard_draft.v1": {"rubric": [RUBRIC], "lines": LINES},
        "sohbat/practice.job_template.v1": {"count": 2, "type": "behavioral", "job_text": POST},
        "sohbat/kit.draft_from_jd.v1": {
            "duration_min": 15,
            "competencies": ["Debugging"],
            "job_text": POST,
        },
        "sohbat/copilot.summary.v1": {"lines": LINES},
        "sohbat/evaluator.practice_feedback.v1": {
            "question": QUESTION,
            "competency": "Debugging",
            "anchors": RUBRIC["anchors"],
            "lines": LINES,
        },
        "tik/summarize-references": {
            "role_title": ROLE,
            "referees": [
                {
                    "id": "a",
                    "relationship": "manager",
                    "answers": [
                        {
                            "question_id": "q1",
                            "question": "How was the collaboration?",
                            "answer": "They gave good feedback.",
                        }
                    ],
                }
            ],
        },
        "tik/redact-sensitive": {"text": "Our colleague was recently treated in a hospital."},
    }
)


PROJECT_LINE = [{"n": 1, "text": "Maintained Python services for 3 years."}]
TRIALS.update({
    "kadr/automation_writer": {
        "stages": [{"ref": "s1", "name": "Interview", "name_en": "Interview", "category": "interview"}],
        "fields": [],
        "tags": ["review"],
        "sentence": "When entering Interview, add the tag review.",
    },
    "kadr/earlier_match": {
        "criteria": [{"ref": "py", "text": "Python experience"}, {"ref": "db", "text": "SQL experience"}],
        "lines": PROJECT_LINE,
    },
    "kadr/field_reader": {
        "fields": [{"ref": "f1", "kind": "number", "label": "Years of Python", "options": [], "hint": ""}],
        "lines": PROJECT_LINE,
    },
    "kadr/field_writer": {"sentence": "Add one number field for years of Python experience."},
    "kadr/report_writer": {
        "groups": ["stage", "job"],
        "fields": [],
        "jobs": [{"ref": "j1", "title": ROLE}],
        "sentence": "Count applications by stage for the Python engineer role in the last 30 days.",
    },
})

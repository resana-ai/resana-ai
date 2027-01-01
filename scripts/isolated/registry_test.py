"""Run against the same live API and PostgreSQL fixture as Core integration tests."""

from datetime import UTC, datetime
from hashlib import sha256
import json
from pathlib import Path

from harness import Core
from jsonschema.validators import validator_for
from registry_fixtures import TRIALS, CLIENT

from resana_core.services.ai import render_prompt

ROOT = Path("/work/registry")
NOW = datetime(2027, 1, 1, 9, 0, tzinfo=UTC)


async def test_templates_register_replay_and_read_back(core: Core):
    definitions = json.loads((ROOT / "inventory.json").read_bytes())
    assert set(definitions) == {"prompts/" + key for key in TRIALS}
    receipt = {}
    for prompt, spec in sorted(definitions.items()):
        _, product, case = prompt.split("/", 2)
        payload = TRIALS[product + "/" + case]
        validator_for(spec["output_schema"]).check_schema(spec["output_schema"])
        for locale in ("en", "fa"):
            context = spec["system"], spec["user"], payload, locale
            rendered = render_prompt(*context, now=NOW)
            assert all(part.strip() for part in rendered), (prompt, locale)
            assert rendered == render_prompt(*context, now=NOW), (prompt, locale)
        client = CLIENT.get(product, product + "-api")
        auth = {"Authorization": "Bearer " + await core.service_token(client)}
        url = "/platform/v1/ai/prompts/" + prompt
        first = await core.http.put(url, json=spec, headers=auth)
        second = await core.http.put(url, json=spec, headers=auth)
        active = await core.http.get(url, headers=auth)
        assert [response.status_code for response in (first, second, active)] == [200, 200, 200], prompt
        record = first.json()
        assert record["prompt_id"] == prompt and record["version"] > 0
        assert record == second.json(), prompt
        current = active.json()
        assert all(current[key] == value for key, value in record.items()), prompt
        assert current["title"] == spec["title"]
        assert current["output_schema"] == spec["output_schema"]
        assert current["params"] == spec.get("params", {})
        body = json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        receipt[prompt] = {
            "revision": current["version"], "definition_sha256": sha256(body).hexdigest(),
            "locales": ["en", "fa"], "client": client,
            "registration": "read-back matched two registrations",
        }
    (ROOT / "read-back.json").write_text(json.dumps(receipt, sort_keys=True))

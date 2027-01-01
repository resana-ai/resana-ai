"""Load one product's registered definitions using its own locked dependencies."""

import json
from pathlib import Path
import sys


PRODUCTS = ("ahanroba", "fori", "kadr", "moaref", "niroo", "pazira", "shafaf", "sohbat", "tavan", "tik")


def definitions(product):
    if product == "ahanroba":
        from register_core_prompts import specs

        return specs()
    if product == "fori":
        from fori_api.platform.prompts import AD_POLISH, AD_POLISH_ID

        return {AD_POLISH_ID: AD_POLISH}
    if product == "moaref":
        from moaref_api.ai.prompts import PROMPTS

        return {p.id: p.spec() for p in PROMPTS}
    if product == "kadr":
        from kadr_api.registration import prompt_specs
        from kadr_api.settings import Settings

        return dict(prompt_specs(Settings.model_construct(prompts_dir="prompts/kadr")))
    if product == "niroo":
        # The Core trial adapter mirrors the December harness. Niroo's native
        # client loads Markdown and JSON directly. This tests only that adapter.
        directory = Path("packages/py-common/src/niroo_common/prompts")
        return {
            "prompts/niroo/" + f.stem: {
                "title": f.stem,
                "system": f.read_text(),
                "user": "{{ input }}",
                "output_schema": json.loads(f.with_suffix(".schema.json").read_text()),
                "params": {"temperature": 0.1, "max_tokens": 2400, "mask_pii": True},
            }
            for f in directory.glob("*.md")
        }
    if product == "pazira":
        from pazira_api.services.copilot import PROMPTS

        return PROMPTS
    if product == "shafaf":
        from shafaf_common.prompts import all_names, load

        entries = [load(name) for name in all_names()]
        return {
            p["id"]: {k: p[k] for k in ("title", "system", "user", "output_schema")}
            | {"params": p.get("params", {})}
            for p in entries
        }
    if product == "sohbat":
        from sohbat_common.prompts import load_all, missing

        absent = missing()
        if absent:
            raise ValueError("Sohbat prompts missing from this checkout: " + ", ".join(absent))
        return {p.id: p.registration() for p in load_all()}
    if product == "tavan":
        from tavan_api.prompt_registry import definitions as tavan_specs

        return tavan_specs()
    if product == "tik":
        from tik_api.prompts import load

        return load()
    raise ValueError(product)


if __name__ == "__main__":
    name = sys.argv[1]
    if name not in PRODUCTS:
        raise ValueError("Unknown product")
    entries = definitions(name)
    if not entries or not all(key.startswith("prompts/" + name + "/") for key in entries):
        raise ValueError("Unexpected prompt identifier")
    Path(sys.argv[2]).write_text(json.dumps(entries, ensure_ascii=False, sort_keys=True))

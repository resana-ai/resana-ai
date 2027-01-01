"""Refresh the public Ahanroba return confirmation reference in an isolated API journey."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

import guides

SPEC = "contracts/openapi/ahanroba-api.json"
PRODUCT = "apps/web/public/reference/catalog.js"
CORE = "src/resana_core/web/static/reference/ahanroba.js"
MIRROR = "resana-core/" + CORE
THREAD = "/v1/inbox/{reply_id}"
PATH = THREAD + "/confirm-return"
FIELDS = ("confirmed_return_date", "return_window")
MODELS = ("ConfirmReturn", "ReturnWindow")


def require_job():
    if not (
        __debug__ and Path("/work/.resana-opensandbox").is_file()
        and not Path("/var/run/docker.sock").exists()
        and Path(__file__).resolve() == guides.JOB / "generate_catalog.py"
        and json.loads((guides.OUT / "runtime.json").read_bytes())["task"] == "journeys"
    ):
        raise ValueError("Use the isolated journeys launcher")


def checked(path):
    if path.resolve() != path or not path.is_file():
        raise ValueError("Missing public catalogue input")
    return path


def original_document(export):
    """Validate the entire addition and reverse just that delta for the baseline check."""
    previous = deepcopy(export)
    paths = previous["paths"]
    schemas = previous["components"]["schemas"]
    operation = paths.pop(PATH)
    expected = deepcopy(paths[THREAD + "/classify"]["post"])
    expected.update(
        summary="Confirm Return",
        description="Confirm an auto-reply's return date on the person's existing active sequence.",
        operationId="confirm_return_v1_inbox__reply_id__confirm_return_post",
    )
    reference = {"$ref": "#/components/schemas/ConfirmReturn"}
    expected["requestBody"]["content"]["application/json"]["schema"] = reference
    expected["responses"]["200"]["content"]["application/json"]["schema"] = reference
    if operation != {"post": expected} or not expected["requestBody"]["required"]:
        raise ValueError("Unexpected confirmation operation, headers or response")
    thread = paths[THREAD]["get"]["responses"]["200"]["content"]["application/json"]
    if thread["schema"] != {"$ref": "#/components/schemas/ReplyThread"}:
        raise ValueError("Unexpected inbox response")

    day = {"type": "string", "format": "date"}
    if schemas.pop("ConfirmReturn") != {
        "type": "object", "title": "ConfirmReturn", "additionalProperties": False,
        "required": ["return_date"], "properties": {"return_date": {
            **day, "title": "Return Date", "description": "Confirmed day of return, within the thread's window.",
        }},
    } or schemas.pop("ReturnWindow") != {
        "type": "object", "title": "ReturnWindow", "required": ["first", "last"],
        "properties": {key: {**day, "title": key.title()} for key in ("first", "last")},
    }:
        raise ValueError("Unexpected return date schema")
    reply = schemas["ReplyThread"]
    fields = reply["properties"]
    if (fields.pop(FIELDS[0]) != {"anyOf": [day, {"type": "null"}], "title": "Confirmed Return Date"}
            or fields.pop(FIELDS[1]) != {"anyOf": [{"$ref": "#/components/schemas/ReturnWindow"}, {"type": "null"}]}
            or reply["required"][-2:] != list(FIELDS)):
        raise ValueError("Unexpected return fields on the inbox thread")
    del reply["required"][-2:]
    return previous


def render():
    """Run under pinned Core's lock. Never evaluate the JavaScript wrappers."""
    core = Path.cwd()
    if core.name != "pinned-core" or core.parent.parent != guides.ROOT:
        raise ValueError("Unexpected reference checkout")
    src = core.parent / "candidate"
    sys.path.insert(0, str(core / "scripts"))
    from build_reference import check_public_paths, reference_script

    raw = checked(src / PRODUCT).read_bytes()
    if raw != checked(core / CORE).read_bytes():
        raise ValueError("The published product and Core catalogues differ")
    prefix, suffix = b"window.ResanaReference(", b");\n"
    if not raw.startswith(prefix) or not raw.endswith(suffix):
        raise ValueError("Unexpected public catalogue wrapper")
    published = json.loads(raw[len(prefix):-len(suffix)])
    if (set(published) != {"meta", "doc"} or published["meta"]["id"] != "ahanroba"
            or reference_script(published).encode() != raw):
        raise ValueError("Unexpected reference identity or encoding")
    export = json.loads(checked(src / SPEC).read_bytes())
    check_public_paths("ahanroba", export)
    check_public_paths("ahanroba", published["doc"])
    # Same omission as build_reference.pack(). Keep the published metadata unchanged.
    export.pop("servers", None)
    old = original_document(export)
    if published["doc"] not in (old, export):
        raise ValueError("Unexpected Ahanroba catalogue drift outside return confirmation")
    if published["doc"] == old:
        published["doc"] = export
    data = reference_script(published).encode()
    if json.loads(data[len(prefix):-len(suffix)]) != published:
        raise ValueError("Unexpected catalogue round trip")
    with (core.parent / "catalog.js").open("xb") as output:
        output.write(data)


def generate_catalog(product, src, case, row, run):
    """Call through generate_tools only after the API's inbox_contracts step."""
    require_job()
    if not (
        product == case["product"] == "ahanroba" and case["kind"] == "api" and case["generate"] == "inbox"
        and src.resolve() == src and src.name == "candidate" and src.parent.parent == guides.ROOT
        and all(re.fullmatch("[0-9a-f]{40}", case[key]) for key in ("base", "revision", "toolsCore"))
        and row["contracts"][SPEC] == guides.digest(checked(src / SPEC))
    ):
        raise ValueError("Expected a freshly exported Ahanroba inbox contract")
    row.update(step="inbox-catalogue", toolsCore=case["toolsCore"])
    if SPEC in row["generated"]:
        # Reconstruct the old export including its servers, using the CLI's exact serialization.
        prior = original_document(json.loads((src / SPEC).read_bytes()))
        before = (json.dumps(prior, ensure_ascii=False, indent=2) + "\n").encode()
        if sha256(before).hexdigest() != row["generated"][SPEC]:
            raise ValueError("The API export also changed outside return confirmation")
    core = src.parent / "pinned-core"
    guides.fetch("resana-core", case["toolsCore"], core)
    run(core, "uv", "sync", "--locked", "--no-dev")
    run(core, ".venv/bin/python", Path(__file__).resolve())
    artifact = checked(src.parent / "catalog.js")
    previous = guides.digest(checked(src / PRODUCT))
    current = guides.digest(artifact)
    row["contracts"].update({PRODUCT: current, MIRROR: current})
    if previous == current:
        return
    if case["revision"] == case["base"] or SPEC not in row["generated"]:
        raise ValueError("Published Ahanroba reference does not reproduce")
    target = src / MIRROR
    if target.resolve() != target or target.exists():
        raise ValueError("Unexpected Core export destination")
    target.parent.mkdir(parents=True, exist_ok=True)
    data = artifact.read_bytes()
    for name in (PRODUCT, MIRROR):
        (src / name).write_bytes(data)
        if guides.digest(src / name) != current:
            raise ValueError("The generated public references differ")
        row["generated"][name] = previous


if __name__ == "__main__":
    require_job()
    render()

"""OpenSandbox journeys overlay. Refresh selected MCP fields with the pinned Core generator."""

import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import guides


WEB = {"jooya": "apps/web", "masir": "masir-web", "jaryan": "services/jaryan-web"}
REFERENCE = Path("src/resana_core/web/static/reference")
SELECTED = {
    "jooya": ("prepare_application", "suggest_letter"),
    "masir": ("update_reminder_settings",),
    "jaryan": ("track_application",),
}


def require_sandbox():
    if not (
        __debug__ and Path("/work/.resana-opensandbox").is_file()
        and not Path("/var/run/docker.sock").exists()
        and Path(__file__).resolve() == guides.JOB / "generate_tools.py"
        and json.loads((guides.OUT / "runtime.json").read_bytes())["task"] == "journeys"
    ):
        raise ValueError("Use the isolated journeys launcher")


def contracts(product):
    """Use the installed product's own discovery implementation. No server startup or tool calls."""
    if product == "jooya":
        from jooya_api.main import ROUTERS, app
        from jooya_api.mcp import CLASSES, SCOPES, build_mcp

        server, _ = build_mcp(app, ROUTERS)
        classes, scopes = CLASSES, SCOPES
    elif product == "masir":
        from masir_api.mcp import actions, build_mcp
        from masir_api.mcp.tools import SCOPES

        server, _ = build_mcp()
        classes = actions.tools()
        scopes = {**SCOPES, **{a.name: actions.scope_of(a) for a in actions.ACTIONS}}
    elif product == "jaryan":
        sys.path.insert(0, str(Path.cwd() / "services/jaryan-api"))
        from app.mcp import CLASSES, SCOPES, build_mcp

        server, _ = build_mcp()
        classes, scopes = CLASSES, SCOPES
    else:
        raise ValueError("Unsupported product")
    tools = asyncio.run(server.list_tools())
    registered = {item.name: item for item in tools}
    if len(registered) != len(tools):
        raise ValueError("Duplicate tool name")
    return {
        name: {
            "class": classes[name], "scope": scopes[name],
            "description": registered[name].description,
            "parameters": registered[name].input_schema,
        }
        for name in SELECTED[product]
    }


def read_js(path, prefix="window.ResanaToolSchema=", suffix=";"):
    if path.resolve() != path or not path.is_file():
        raise ValueError("Expected a checked-in reference")
    text = path.read_text().strip()
    if not text.startswith(prefix) or not text.endswith(suffix):
        raise ValueError("Unexpected reference wrapper")
    return json.loads(text[len(prefix):-len(suffix)])


def merge(product, old, current):
    """Leave unrelated tools, presentation text and schema annotations untouched."""
    if old["product"] != product or set(current) != set(SELECTED[product]):
        raise ValueError("Wrong tool selection")
    for name, live in current.items():
        published = old["tools"][name]
        if any(live[k] != published[k] for k in ("class", "scope")):
            raise ValueError("Changed tool authority requires separate review")
        before, after = published["parameters"], live["parameters"]
        if (before["properties"].keys() != after["properties"].keys()
                or set(before.get("required", [])) != set(after.get("required", []))):
            raise ValueError("Unexpected tool argument change")
        if product == "jaryan":
            def url_field(schema):
                string, = (item for item in schema["properties"]["external_url"]["anyOf"]
                           if item["type"] == "string")
                return string

            url_field(before)["pattern"] = url_field(after)["pattern"]
        else:
            published["description"] = live["description"].strip()
            if product == "masir":
                for field in ("quiet_hours_start", "quiet_hours_end"):
                    before["properties"][field]["description"] = after["properties"][field]["description"]
    return old


def render(product):
    """Run in Core's locked environment and generate both attachments in a scratch directory."""
    core = Path.cwd()
    sys.path.insert(0, str(core / "scripts"))
    from build_reference import TALENT, tool_attachment

    if TALENT[product] != WEB[product]:
        raise ValueError("Changed public reference directory")
    output = core.parent / "references"
    folder = core.parent / "candidate" / WEB[product] / "public/reference"
    meta = read_js(folder / "catalog.js", "window.ResanaReference(", ");")["meta"]
    current = json.loads((output / "selected.json").read_bytes())
    candidate = merge(product, read_js(folder / "tools.js"), current)
    mirror = merge(product, read_js(core / REFERENCE / f"{product}.tools.js"), current)
    if meta["id"] != product or candidate != mirror:
        raise ValueError("Product and Core have unrelated tool differences")
    source = output / f"{product}tools.json"
    source.write_text(json.dumps(candidate["tools"], ensure_ascii=False))
    tool_attachment(product, meta, output, output, output)
    if read_js(output / "tools.js") != candidate:
        raise ValueError("Generated schema differs from the reviewed update")


def run(folder, *command):
    env = {key: os.environ[key] for key in (
        "PATH", "HOME", "LANG", "TZ", "UV_PYTHON_DOWNLOADS", "PYTHONDONTWRITEBYTECODE",
    )}
    result = subprocess.run(
        command, cwd=folder, env={**env, "ENVIRONMENT": "test", "ENV": "test"},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=360,
    )
    if result.returncode:
        classes = sorted(set(re.findall(r"\b\w+(?:Error|Exception)\b", result.stdout)))
        lines = re.findall(r"(\w+\.py)\", line (\d+)", result.stdout)
        raise ValueError(f"Tool export failed in {folder.name}: {classes[:4]} {lines[-4:]}")


def generate_tools(product, src, case, row):
    """Call after API tests and quality, with case['toolsCore'] pinned by stage.py."""
    require_sandbox()
    if product == "ahanroba" and case.get("generate") == "inbox":
        from generate_catalog import generate_catalog
        return generate_catalog(product, src, case, row, run)
    revision = case["toolsCore"]
    if not (
        product in WEB and case["kind"] == "api" and case.get("product", product) == product
        and src.resolve() == src and src.name == "candidate" and src.parent.parent == guides.ROOT
        and re.fullmatch("[0-9a-f]{40}", revision)
        and re.fullmatch("[0-9a-f]{40}", case["revision"])
    ):
        raise ValueError("Unexpected journey source or reference pin")
    if product == "jaryan" and case["base"] == case["revision"]:
        row["step"] = "product-contracts"
        run(src, ".venv/bin/python", "scripts/write-contracts.py", "--check")
        row["contractsCurrent"] = True
    row.update(step="tool-discovery", toolsCore=revision)
    output = src.parent / "references"
    output.mkdir()
    script = Path(__file__).resolve()
    run(src, ".venv/bin/python", script, "discover", product)
    row["step"] = "tool-reference"
    core = src.parent / "pinned-core"
    guides.fetch("resana-core", revision, core)
    run(core, "uv", "sync", "--locked", "--no-dev")
    run(core, ".venv/bin/python", script, "render", product)
    files = {
        Path(WEB[product]) / "public/reference/tools.js": output / "tools.js",
        Path("resana-core") / REFERENCE / f"{product}.tools.js": output / f"{product}.tools.js",
    }
    if len({guides.digest(path) for path in files.values()}) != 1:
        raise ValueError("The generated references differ")
    row["contracts"] = {}
    for relative, artifact in files.items():
        target = src / relative
        if target.resolve() != target:
            raise ValueError("Unexpected reference output location")
        original = core / relative.relative_to("resana-core") if relative.parts[0] == "resana-core" else target
        previous = guides.digest(original)
        row["contracts"][relative.as_posix()] = guides.digest(artifact)
        if previous == row["contracts"][relative.as_posix()]:
            continue
        if case["base"] == case["revision"]:
            raise ValueError("Published reference does not reproduce")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(artifact, target)
        row.setdefault("generated", {})[relative.as_posix()] = previous
    row["refreshedTools"] = list(SELECTED[product])


if __name__ == "__main__":
    require_sandbox()
    mode, code = sys.argv[1:]
    cwd = Path.cwd()
    if code not in WEB or cwd.parent.parent != guides.ROOT:
        raise ValueError("Unexpected reference workspace")
    if mode == "discover" and cwd.name == "candidate":
        (cwd.parent / "references/selected.json").write_text(json.dumps(contracts(code)))
    elif mode == "render" and cwd.name == "pinned-core":
        render(code)
    else:
        raise ValueError("Unexpected reference step")

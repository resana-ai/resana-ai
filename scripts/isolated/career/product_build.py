"""Build and start one real product web client at a time in the career job."""

from contextlib import asynccontextmanager
from functools import cache
import os
from pathlib import Path
import secrets
import shutil
import sys
from urllib.parse import urlencode, urlsplit

from progress import mark

SOURCE = Path("/work/src")
APPS = {
    # Relative app path, pnpm workspace dependency selector, readiness destination.
    "jaryan": ("services/jaryan-web", "jaryan-web...", "/tracker"),
    "masir": ("masir-web", "masir-web...", "/saved?view=own"),
    "jooya": ("apps/web", "web...", "/applications"),
}


@cache
def node_tools():
    """Install verified archives once, outside the product and test environments."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import theme

    version = "12.14.0"
    node = theme.npm("node-linux-x64", theme.NODE)
    manager = theme.npm("pnpm", version) / theme.PNPM[version]
    os.environ.update(
        PATH=str(node) + ":" + os.environ["PATH"], CI="true", NEXT_TELEMETRY_DISABLED="1",
        NODE_OPTIONS="--max-old-space-size=2560", RAYON_NUM_THREADS="2",
    )
    return manager


def build_web(product, invoke):
    relative, selector, _ = APPS[product]
    repo = SOURCE / product
    app = repo / relative
    assert not any((app / filename).exists() for filename in (
        ".env", ".env.local", ".env.production", ".env.production.local",
    ))
    mark("install")
    pnpm = node_tools()
    invoke("node", pnpm, "--filter", selector, "install", "--frozen-lockfile",
           "--ignore-scripts", directory=repo)
    mark("build")
    invoke("node", "scripts/brand-assets.mjs", directory=app)
    invoke("node", "node_modules/next/dist/bin/next", "build", "--webpack", directory=app)
    standalone = app / ".next/standalone" / relative
    if not (standalone / "server.js").is_file():
        raise FileNotFoundError
    for part in ("public", ".next/static"):
        shutil.copytree(app / part, standalone / part, dirs_exist_ok=True)


@asynccontextmanager
async def web_site(product, issuer, web, api, basic_env, process, ready):
    mark("web")
    for origin in (issuer, web, api):
        parts = urlsplit(origin)
        assert parts.port and origin == f"http://127.0.0.1:{parts.port}"
    relative, _, destination = APPS[product]
    standalone = SOURCE / product / relative / ".next/standalone" / relative
    env = {
        **basic_env, "APP_URL": web, "OIDC_ISSUER": issuer, "API_INTERNAL_URL": api,
        "HOSTNAME": "127.0.0.1", "PORT": str(urlsplit(web).port), "NEXT_TELEMETRY_DISABLED": "1",
        "NODE_ENV": "production", "ENVIRONMENT": "test", "SESSION_SECRET": secrets.token_hex(32),
        "MASIR_AI_ENABLED": "false", "JOOYA_AI_ENABLED": "false",
    }
    async with process(standalone, env, "node", "server.js") as server:
        login = web + "/api/auth/login?" + urlencode({"returnTo": destination})
        await ready(server, login, 307)
        yield

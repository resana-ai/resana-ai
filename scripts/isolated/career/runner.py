"""Run one product at a time and retain only aggregate checks from the session."""

import os
import re
import secrets
import shutil
import signal
import socket
import subprocess as sp
import sys
import tempfile
import time
from contextlib import contextmanager, ExitStack
from pathlib import Path
import json

from progress import PRODUCTS, REPORT, mark, write

WORK = Path("/work")
JOB = WORK / "job/career"
SOURCE = WORK / "src"
CORE = SOURCE / "resana-core"
PG = Path("/usr/lib/postgresql/17/bin")


def invoke(*command, directory=WORK):
    sp.run(command, cwd=directory, stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=420, check=True)


@contextmanager
def service(base, port, *command):
    with sp.Popen(command, cwd=base, stdout=sp.DEVNULL, stderr=sp.DEVNULL) as child:
        try:
            for _ in range(150):
                if child.poll() is not None:
                    raise RuntimeError("local service exited")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                raise TimeoutError("service")
            yield
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(5)
                except sp.TimeoutExpired:
                    child.kill()


@contextmanager
def services(product):
    # A separate cluster, two databases, empty cache and empty mailbox per product.
    with tempfile.TemporaryDirectory(dir="/tmp") as root, ExitStack() as stack:
        base = Path(root)
        password = secrets.token_hex(32)
        key = base / "initial"
        key.write_text(password + "\n")
        for path in (key, base):
            shutil.chown(path, user="postgres", group="postgres")

        def pg(tool, *args):
            invoke("runuser", "-u", "postgres", "--", PG / tool, *args, directory="/tmp")

        pg("initdb", "-D", base / "db", "--locale=C.UTF-8", "--auth-local=peer",
           "--auth-host=scram-sha-256", f"--pwfile={key}")
        key.unlink()
        ctl = ("-D", base / "db", "-w")
        pg("pg_ctl", *ctl, "-l", base / "log", "-o", f"-h 127.0.0.1 -p 25580 -k {base}", "start")
        stack.callback(pg, "pg_ctl", *ctl, "-m", "fast", "stop")
        for name in ("core", product):
            pg("createdb", "-h", base, "-p", "25580", "career_" + name)
        stack.enter_context(service(
            base, 25581, "valkey-server", "--bind", "127.0.0.1", "--port", "25581",
            "--save", "", "--appendonly", "no", "--dir", base,
        ))
        stack.enter_context(service(
            base, 25583, WORK / "mailpit", "--listen", "127.0.0.1:25583",
            "--smtp", "127.0.0.1:25582", "--disable-version-check",
        ))
        yield {
            "CORE_TEST_POSTGRES": f"postgresql+asyncpg://postgres:{password}@127.0.0.1:25580/career_core",
            "CORE_TEST_REDIS": "redis://127.0.0.1:25581/0",
            "CORE_TEST_MAILPIT": "http://127.0.0.1:25583",
            "CORE_TEST_SMTP_PORT": "25582",
        }


def exercise(product, urls):
    env = {
        **{key: os.environ[key] for key in ("PATH", "HOME", "LANG", "TZ")},
        **urls,
        "PYTHONPATH": os.pathsep.join([str(JOB), str(CORE / "tests/integration")]),
        "PYTHONDONTWRITEBYTECODE": "1",
        "NO_PROXY": "127.0.0.1,localhost,::1",
        "HTTP_PROXY": "http://127.0.0.1:1",
        "HTTPS_PROXY": "http://127.0.0.1:1",
        "CORE_ENV": "test",
        "CORE_AI_CATALOG_REFRESH_HOURS": "0",
        "CAREER_PRODUCT": product,
    }
    mark("collection")
    with sp.Popen(
        [".venv/bin/python", "-m", "pytest", "-q", "--tb=short", "--show-capture=no",
         "--assert=plain", "-p", "no:cacheprovider", "tests/integration/test_career.py"],
        cwd=CORE, env=env, start_new_session=True, stdout=sp.PIPE, stderr=sp.STDOUT,
    ) as process:
        try:
            raw = process.communicate(timeout=350)[0].decode(errors="replace")
        except sp.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise
    # Neither failure text nor assertion values are emitted, even on early failure.
    clean = re.search(r"^live model requests: 0\s*$", raw, re.M) is not None
    success = process.returncode == 0 and "1 passed" in raw and clean
    data = json.loads(REPORT.read_text())
    row = data["products"][product]
    row["zero_model_requests_confirmed"] = clean
    if not success:
        row["locations"] = re.findall(
            r"\b(?:test_career|flows|views|progress|actions|conftest|harness)[.]py:[0-9]+\b", raw,
        )[-4:]
    write(data)
    return success


def sync(directory):
    packages = () if directory == CORE else ("--all-packages",)
    invoke("uv", "sync", "--locked", "--python", "3.14", *packages, directory=directory)


def build_tracker():
    # Use the same verified npm archives as the isolated UI checks.
    sys.path.insert(0, str(JOB.parent))
    import theme

    mark("install")
    os.environ.update(
        PATH=str(theme.npm("node-linux-x64", theme.NODE)) + ":" + os.environ["PATH"],
        CI="true", NEXT_TELEMETRY_DISABLED="1", RAYON_NUM_THREADS="2",
        NODE_OPTIONS="--max-old-space-size=2560",
    )
    version = "12.14.0"
    pnpm = theme.npm("pnpm", version) / theme.PNPM[version]
    repo = SOURCE / "jaryan"
    invoke("node", pnpm, "--filter", "jaryan-web...", "install", "--frozen-lockfile",
           "--ignore-scripts", directory=repo)
    mark("build")
    web = repo / "services/jaryan-web"
    invoke("node", "scripts/brand-assets.mjs", directory=web)
    invoke("node", "node_modules/next/dist/bin/next", "build", "--webpack", directory=web)
    standalone = web / ".next/standalone/services/jaryan-web"
    if not (standalone / "server.js").is_file():
        raise FileNotFoundError
    for part in ("public", ".next/static"):
        shutil.copytree(web / part, standalone / part, dirs_exist_ok=True)


def main():
    if (Path.cwd() != WORK or Path(__file__).resolve().parent != JOB
            or not (WORK / ".resana-opensandbox").is_file()
            or json.loads((REPORT.parent / "runtime.json").read_text())["task"] != "career"):
        raise RuntimeError("Use the isolated launcher")
    data = {"passed": False, "phase": "setup", "products": {
        name: {"passed": False, "phase": "queued", "verified": []} for name in PRODUCTS
    }}
    write(data)
    sync(CORE)
    data["phase"] = "products"
    write(data)
    # Collect inside Core to use its existing integration fixtures and request counter.
    target = CORE / "tests/integration/test_career.py"
    with target.open("x") as test:
        test.write((JOB / "exercise.py").read_text())
    try:
        for product in PRODUCTS:
            os.environ["CAREER_PRODUCT"] = product
            success = False
            try:
                mark("sync")
                sync(SOURCE / product)
                if product == "jaryan":
                    build_tracker()
                mark("database")
                with services(product) as urls:
                    success = exercise(product, urls)
                    if success:
                        mark("cleanup")
            except Exception as exc:
                success = False
                data = json.loads(REPORT.read_text())
                data["products"][product]["error"] = (
                    "timeout" if isinstance(exc, (TimeoutError, sp.TimeoutExpired)) else "setup-or-process"
                )
                write(data)
            if success:
                mark("complete")
            data = json.loads(REPORT.read_text())
            row = data["products"][product]
            row["passed"] = success
            write(data)
            print(product, "passed" if success else "stopped at " + row["phase"], flush=True)
    finally:
        target.unlink()
    data["passed"] = all(item["passed"] for item in data["products"].values())
    data["phase"] = "complete" if data["passed"] else "incomplete"
    write(data)
    return 0 if data["passed"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit("Career runner stopped, see aggregate receipt") from None

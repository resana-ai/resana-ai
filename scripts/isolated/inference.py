"""Real CPU inference through the pinned Core prompt API. No hosted AI keys."""
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from time import monotonic, sleep
from urllib.request import ProxyHandler, build_opener
from xml.etree import ElementTree

import guides
from journeys import database
from registry import CORE, ROOT, assemble, inputs

OUTPUT = guides.OUT / "inference.json"
TRIAL = ROOT / "model-result.json"
ASSETS = {
    "llama-b8192.tar.gz": (
        "https://github.com/ggml-org/llama.cpp/releases/download/b8192/llama-b8192-bin-ubuntu-x64.tar.gz",
        25151808, "7f98074d1d5596bd8153b5a23aaa5ed77a3759ded9527f39e24d1695c45c35f3",
    ),
    "Qwen3-4B-Q4_K_M.gguf": (
        "https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q4_K_M.gguf",
        2497280256, "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5",
    ),
}
CASES = {
    "kadr": ["kadr/field_reader", "kadr/job_writer"],
    "absence": ["ahanroba/ooo_date_extractor"],
    "hire": ["kadr/job_brief", "ahanroba/ooo_date_extractor", "fori/ad_polish"],
    "shared": ["pazira/handbook_answer", "tavan/suggest-components"],
    "guided": ["ahanroba/reply_classifier", "tik/match-employer-name",
               "shafaf/extract-ad-salary", "sohbat/kit.lint_fairness.v1"],
}


def fetch(name, report):
    url, size, digest = ASSETS[name]
    target = ROOT / name
    result = subprocess.run([
        "curl", "-qfsSL", "--proto", "=https", "--proto-redir", "=https",
        "--connect-timeout", "24", "--max-time", "350", "--retry", "2",
        "--retry-max-time", "460", "--max-filesize", str(size),
        "--output", target, "--write-out", "%{http_code}", url,
    ], timeout=530, capture_output=True)
    info = report["artifacts"][name] = {
        "status": int(result.stdout) if result.stdout.isdigit() else 0, "exit": result.returncode,
        "bytes": target.stat().st_size if target.is_file() else 0,
    }
    if result.returncode or info["bytes"] != size:
        raise RuntimeError("Asset transfer failed")
    with target.open("rb") as fp:
        info["sha256"] = file_digest(fp, "sha256").hexdigest()
    if info["sha256"] != digest:
        raise ValueError("Mismatched asset")
    return target


@contextmanager
def server(report, save):
    save("engine")
    archive = fetch("llama-b8192.tar.gz", report)
    folder = ROOT / "llama"
    folder.mkdir()
    with tarfile.open(archive) as tar:
        tar.extractall(path=folder, filter="data")
    binary, = folder.rglob("llama-server")
    env = {"PATH": os.environ["PATH"], "HOME": str(ROOT), "LANG": "C.UTF-8",
           "LD_LIBRARY_PATH": str(binary.parent), "OMP_NUM_THREADS": "3"}
    binary.chmod(0o755)
    version = subprocess.run([binary, "--version"], env=env, capture_output=True, timeout=20)
    if version.returncode:
        report.update(binary_status=version.returncode, missing_libraries=re.findall(
            r"[\w.-]+\.so[.\d]*(?=: cannot open shared object)", version.stderr.decode(errors="ignore")))
        raise RuntimeError("Unable to run the pinned inference engine")
    save("weights")
    weights = fetch("Qwen3-4B-Q4_K_M.gguf", report)
    save("loading")
    cmd = [
        binary, "-m", weights, "--alias", "Qwen3-4B", "--host", "127.0.0.1", "--port", "18191",
        "-ngl", "0", "-t", "3", "-c", "12288", "-np", "1", "--jinja",
        "--chat-template-kwargs", '{"enable_thinking":false}', "--seed", "42",
    ]
    # Keep completions, model logs and service identifiers inside the disposable instance.
    with subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL) as process:
        try:
            client = build_opener(ProxyHandler({}))
            for _ in range(150):
                if process.poll() is not None:
                    report["engine_exit"] = process.returncode
                    raise RuntimeError("Model exited during initialization")
                try:
                    with client.open("http://127.0.0.1:18191/health", timeout=2) as reply:
                        if json.load(reply).get("status") == "ok":
                            break
                except OSError:
                    pass
                sleep(0.5)
            else:
                raise TimeoutError("Model readiness")
            yield
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(12)
                except subprocess.TimeoutExpired:
                    process.kill()


def main():
    assert Path.cwd() == Path("/work") and json.loads((guides.OUT / "runtime.json").read_text())["task"] == "inference"
    pins = inputs()
    suite = (guides.JOB / "inference-suite").read_text().strip()
    # The separate career runner reuses only the model server, never these fixtures.
    import hire_cases
    import shared_cases
    suites = {**CASES, **hire_cases.GROUPS, **shared_cases.GROUPS}
    names = ["prompts/" + p for p in suites[suite]]
    expected = 2 * len(names) + {"absence": 6, "guided": 2}.get(suite, 0)
    started = monotonic()
    result = dict(passed=False, revisions=pins, suite=suite, artifacts={}, scope="Local CPU model in OpenSandbox only")
    def save(phase):
        result.update(phase=phase, seconds=round(monotonic() - started, 3))
        if TRIAL.exists():
            result["trial"] = json.loads(TRIAL.read_bytes())
        OUTPUT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")

    try:
        inventory = assemble(pins, result, save)
        assert set(names) <= set(inventory)
        target = "tests/integration/test_core_inference.py"
        shutil.copyfile(guides.JOB / "core_inference.py", CORE / target)
        shutil.copyfile(guides.JOB / "absence_cases.py", CORE / "tests/integration/absence_cases.py")
        for helper in ("guided_cases.py", "shared_cases.py", "hire_cases.py"):
            shutil.copyfile(guides.JOB / helper, CORE / "tests/integration" / helper)
        shutil.copyfile(guides.JOB / "registry_fixtures.py", CORE / "tests/integration/registry_fixtures.py")
        xml = ROOT / "trial.xml"
        with server(result, save), database("resana-core") as urls:
            save("inference")
            env = {key: os.environ[key] for key in (
                "PATH", "HOME", "LANG", "TZ", "UV_PYTHON_DOWNLOADS", "PYTHONDONTWRITEBYTECODE"
            )}
            if suite == "absence":
                env["RESANA_ABSENCE_CASES"] = "1"
            if suite == "guided":
                env["RESANA_GUIDED_CASES"] = "1"
            test = subprocess.run([
                ".venv/bin/python", "-m", "pytest", "--tb=short", "--show-capture=no", "--assert=plain",
                "-q", "--junitxml", xml, target,
            ], cwd=CORE, env={**env, **urls, "RESANA_MODEL_PROMPTS": ",".join(names)},
                capture_output=True, text=True, errors="replace", timeout=120 + 195 * expected)
            # Never print the test report, exception messages, prompts or response bodies.
            log = test.stdout + "\n" + test.stderr
            counters = re.findall(r"(?m)^live model requests: ([0-9]+)\s*$", log)
            result.update(exit=test.returncode, counted_requests=[int(n) for n in counters])
            if test.returncode:
                result["errors"] = sorted(set(re.findall(r"\b\w+(?:Error|Exception)\b", log)))[:12]
                result["locations"] = re.findall(r"\b\w+\.py:[0-9]+", log)[-12:]
            save("review")
        tests = ElementTree.parse(xml).findall(".//testcase")
        trial = result.get("trial", {})
        assert test.returncode == 0 and len(tests) == 1 and not list(tests[0])
        assert result["counted_requests"] == [expected]
        assert trial["passed"] and trial["requested"] == trial["verified"] == expected
        assert trial["input_tokens"] > 0 and trial["output_tokens"] > 0
        assert trial["registration_replays"] == len(names)
        if suite != "absence":
            assert [(row["prompt"], row["locale"]) for row in trial["cases"]] == [
                (name, lang) for name in names for lang in ("en", "fa")
            ]
            assert all(row["passed"] and row["metered"] and row["schema"] for row in trial["cases"])
        if suite == "guided":
            assert [row["locale"] for row in trial["playbooks"]] == ["en", "fa"]
            assert all(row["passed"] and row["metered"] and row["playbook"] == "pipeline_snapshot"
                       and row["reads"] == row["priorities"] == 2 for row in trial["playbooks"])
        result.update(passed=True, finished=datetime.now(UTC).isoformat())
        save("complete")
    except Exception as exc:
        result["reason"] = type(exc).__name__
        save(result.get("phase", "initialize"))
        raise SystemExit("Unverified inference. Inspect the aggregate evidence.") from None


if __name__ == "__main__":
    main()

"""Re-run the local checks and regenerate the public evidence files.

Usage (from anywhere):

    python scripts/collect_evidence.py

This helper only runs local processes inside this project: compileall,
unittest, ``--help`` and the deterministic demo.  It never makes a network
call and never needs an API key.  It writes:

* evidence/test-results.txt  (full command transcript)
* evidence/demo-result.json  (raw stdout of the demo command)
* evidence/demo/<run_id>.json (metadata produced by that demo run)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
DEMO_LOG_DIR = EVIDENCE / "demo"
DEMO_RESULT = EVIDENCE / "demo-result.json"
TEST_RESULTS = EVIDENCE / "test-results.txt"


def _child_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("XAI_API_KEY", None)
    return env


def _run(args: list[str]) -> tuple[int, str]:
    completed = subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        env=_child_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=300,
    )
    stdout = completed.stdout.decode("utf-8", errors="replace")
    stderr = completed.stderr.decode("utf-8", errors="replace")
    combined = (stdout + stderr).replace("\r\n", "\n")
    return completed.returncode, combined


def main() -> int:
    os.chdir(ROOT)
    EVIDENCE.mkdir(exist_ok=True)
    transcript: list[str] = []
    failures: list[str] = []

    def record(title: str, command: str, code: int, output: str) -> None:
        transcript.append(f"===== {title} =====")
        transcript.append(f"$ {command}")
        transcript.append(output.rstrip("\n") if output.strip() else "(no output)")
        transcript.append(f"[exit code: {code}]")
        transcript.append("")
        if code != 0:
            failures.append(f"{title} (exit {code})")

    started = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    transcript.append("AgentRoute Lite - evidence transcript")
    transcript.append(f"Generated at {started} (UTC) on Python {sys.version.split()[0]}")
    transcript.append(f"Working directory: {ROOT.name} (project root)")
    transcript.append("All commands below were executed locally. No live cloud request is part of this transcript.")
    transcript.append("")

    transcript.append(f"Python: {sys.version.strip()}")
    transcript.append("")

    code, output = _run(["-m", "compileall", "-q", "agentroute", "tests", "scripts"])
    record("Compile check", "python -m compileall -q agentroute tests scripts", code, output)

    code, test_output = _run(["-m", "unittest", "discover", "-s", "tests", "-v"])
    record("Unit tests", "python -m unittest discover -s tests -v", code, test_output)

    code, help_output = _run(["-m", "agentroute", "--help"])
    record("CLI help", "python -m agentroute --help", code, help_output)

    task = (ROOT / "examples" / "example-task.txt").read_text(encoding="utf-8").strip()
    # Preserve earlier evidence; the exact matching run_id identifies this run.
    demo_args = [
        "-m",
        "agentroute",
        "run",
        "--provider",
        "demo",
        "--task",
        task,
        "--log-dir",
        "evidence/demo",
    ]
    completed = subprocess.run(
        [sys.executable, *demo_args],
        cwd=ROOT,
        env=_child_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=60,
    )
    demo_stdout = completed.stdout.replace(b"\r\n", b"\n")
    demo_stderr = completed.stderr.decode("utf-8", errors="replace").replace("\r\n", "\n")
    DEMO_RESULT.write_bytes(demo_stdout)
    demo_text = demo_stdout.decode("utf-8", errors="replace")
    shown = demo_text + (demo_stderr if demo_stderr.strip() else "")
    record(
        "Offline demo (synthetic task from examples/example-task.txt)",
        f"python -m agentroute run --provider demo --task {json.dumps(task)} --log-dir evidence/demo",
        completed.returncode,
        shown,
    )
    parsed = {}
    try:
        parsed = json.loads(demo_stdout.decode("utf-8"))
        if parsed.get("simulated") is not True or parsed.get("status") != "ok":
            failures.append("demo result did not report simulated:true status:ok")
    except (ValueError, UnicodeDecodeError) as exc:
        failures.append(f"demo stdout was not valid UTF-8 JSON: {exc}")

    run_id = parsed.get("run_id") if isinstance(parsed, dict) else None
    log_files = [path for path in DEMO_LOG_DIR.glob("*.json") if path.stem == run_id]
    transcript.append("===== Demo metadata log =====")
    if log_files:
        transcript.append(f"File: evidence/demo/{log_files[0].name}")
        transcript.append(log_files[0].read_text(encoding="utf-8").rstrip("\n"))
    else:
        transcript.append("(no metadata file found)")
        failures.append("demo metadata log missing")
    transcript.append("")

    transcript.append(f"RESULT: {'FAILED: ' + '; '.join(failures) if failures else 'ALL RECORDED COMMANDS EXITED 0'}")
    TEST_RESULTS.write_text("\n".join(transcript) + "\n", encoding="utf-8", newline="\n")

    print(f"Wrote {TEST_RESULTS.relative_to(ROOT)}")
    print(f"Wrote {DEMO_RESULT.relative_to(ROOT)}")
    for log_file in log_files:
        print(f"Wrote {log_file.relative_to(ROOT)}")
    print(f"Overall: {'FAILED' if failures else 'OK'}")
    for failure in failures:
        print(f"  - {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

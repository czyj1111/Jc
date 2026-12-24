"""Tests for AgentRoute Lite.

Every network interaction in this suite is either an in-process fake opener
or a short-lived loopback (127.0.0.1) server.  No test contacts xAI or the
public internet.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from agentroute import providers, runner
from agentroute.__main__ import main

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ALLOWED_LOG_KEYS = {
    "provider",
    "status",
    "simulated",
    "duration_ms",
    "usage",
    "run_id",
    "timestamp",
    "error_code",
}


class FakeResponse:
    """A minimal context-manager response compatible with urllib responses."""

    def __init__(self, body: bytes | str = b"", status: int = 200) -> None:
        self._body = body.encode("utf-8") if isinstance(body, str) else body
        self.status = status

    def read(self, amount: int = -1) -> bytes:
        if amount is None or amount < 0:
            return self._body
        return self._body[:amount]

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, exc_type, exc, traceback) -> bool:
        return False


class FakeOpener:
    """Records each request and returns or raises a configured outcome."""

    def __init__(self, response: FakeResponse | None = None, error: BaseException | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[dict] = []

    def open(self, request, timeout=None):
        self.calls.append({"request": request, "timeout": timeout})
        if self.error is not None:
            raise self.error
        if self.response is None:
            raise AssertionError("FakeOpener has no configured response")
        return self.response


def header(request, name: str):
    for key, value in request.header_items():
        if key.lower() == name.lower():
            return value
    return None


def sent_json(request) -> dict:
    return json.loads(request.data.decode("utf-8"))


def xai_payload(text: str = "Mocked xAI answer.", input_tokens=17, output_tokens=9) -> dict:
    return {
        "id": "resp_mock",
        "object": "response",
        "status": "completed",
        "model": "mock-model",
        "output": [
            {
                "type": "message",
                "id": "msg_mock",
                "role": "assistant",
                "status": "completed",
                "content": [
                    {"type": "output_text", "text": text, "annotations": []},
                ],
            }
        ],
        "usage": {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        },
    }


def ollama_payload(
    text: str = "Mocked Ollama answer.",
    prompt_eval_count: int | None = 26,
    eval_count: int | None = 7,
) -> dict:
    payload = {
        "model": "mock-local-model",
        "created_at": "2026-12-25T00:00:00Z",
        "message": {"role": "assistant", "content": text},
        "done": True,
        "done_reason": "stop",
    }
    if prompt_eval_count is not None:
        payload["prompt_eval_count"] = prompt_eval_count
    if eval_count is not None:
        payload["eval_count"] = eval_count
    return payload


def http_error(status: int, body: bytes | str = b"raw upstream failure body") -> urllib.error.HTTPError:
    data = body.encode("utf-8") if isinstance(body, str) else body
    return urllib.error.HTTPError(
        providers.XAI_URL,
        status,
        f"raw-reason-{status}",
        {"X-Raw-Error": "raw-header-value"},
        io.BytesIO(data),
    )


class AgentRouteTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory(prefix="agentroute-test-")
        self.addCleanup(self._temp.cleanup)
        self.temp_dir = Path(self._temp.name)
        self.log_dir = self.temp_dir / "logs"

    def run_cli(self, args: list[str], *, extra_env: dict | None = None) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env.pop("XAI_API_KEY", None)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, "-m", "agentroute", *args],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )

    def read_logs(self, directory: Path | None = None) -> list[dict]:
        log_dir = directory or self.log_dir
        return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(log_dir.glob("*.json"))]

    # 1. Demo behaviour -------------------------------------------------
    def test_demo_is_deterministic_ok_and_simulated(self) -> None:
        task = "  Draft a three-step maintenance checklist for a synthetic bike shed.  "
        first = runner.run_task("demo", task, log_dir=self.log_dir)
        second = runner.run_task("demo", task, log_dir=self.log_dir)

        self.assertEqual(first["status"], "ok")
        self.assertEqual(first["provider"], "demo")
        self.assertIs(first["simulated"], True)
        self.assertEqual(first["usage"], {"input_tokens": None, "output_tokens": None})
        self.assertIsInstance(first["duration_ms"], int)
        self.assertGreaterEqual(first["duration_ms"], 0)
        self.assertEqual(first["output"], second["output"])
        self.assertTrue(first["output"].startswith("[SIMULATED DEMO"))
        self.assertIn("not generated by an AI model", first["output"])
        self.assertNotEqual(first["run_id"], second["run_id"])

        response = providers.execute("demo", task)
        self.assertEqual(response.provider, "demo")
        self.assertIs(response.simulated, True)
        self.assertEqual(response.output, first["output"])

    # 2. Demo CLI contract ---------------------------------------------
    def test_demo_cli_stdout_is_single_json_object(self) -> None:
        result = self.run_cli(
            [
                "run",
                "--provider",
                "demo",
                "--task",
                "Summarize a maintenance checklist",
                "--log-dir",
                str(self.log_dir),
            ]
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1)
        payload = json.loads(result.stdout)
        for key in ("provider", "status", "simulated", "output", "duration_ms", "usage"):
            self.assertIn(key, payload)
        self.assertEqual(payload["provider"], "demo")
        self.assertEqual(payload["status"], "ok")
        self.assertIs(payload["simulated"], True)
        self.assertIn("not generated by an AI model", payload["output"])
        self.assertEqual(payload["usage"], {"input_tokens": None, "output_tokens": None})
        self.assertIsInstance(payload["duration_ms"], int)
        uuid.UUID(payload["run_id"])

        log_files = list(self.log_dir.glob("*.json"))
        self.assertEqual(len(log_files), 1)
        self.assertEqual(log_files[0].name, f"{payload['run_id']}.json")
        logged = json.loads(log_files[0].read_text(encoding="utf-8"))
        self.assertEqual(logged["run_id"], payload["run_id"])
        self.assertEqual(logged["status"], "ok")

    # 3. One fresh metadata file per run -------------------------------
    def test_each_run_gets_unique_log_file_without_overwriting(self) -> None:
        for _ in range(2):
            result = self.run_cli(
                [
                    "run",
                    "--provider",
                    "demo",
                    "--task",
                    "Synthetic repeatable demo task",
                    "--log-dir",
                    str(self.log_dir),
                ]
            )
            self.assertEqual(result.returncode, 0, result.stderr)

        files = sorted(self.log_dir.glob("*.json"))
        self.assertEqual(len(files), 2)
        self.assertNotEqual(files[0].name, files[1].name)
        logs = self.read_logs()
        self.assertEqual(len({entry["run_id"] for entry in logs}), 2)
        self.assertTrue(all(entry["status"] == "ok" for entry in logs))
        for path, entry in zip(files, logs):
            self.assertEqual(path.stem, entry["run_id"])
            self.assertIn("run_id", json.loads(path.read_text(encoding="utf-8")))

    # 4. Metadata minimisation -----------------------------------------
    def test_run_log_contains_only_metadata_and_no_task_output_secrets(self) -> None:
        task_sentinel = "PRIVATE-TASK-SENTINEL-7f3c2b"
        output_sentinel = "PRIVATE-OUTPUT-SENTINEL-9d1e"
        key_sentinel = "sk-test-SECRET-KEY-4c8f"
        raw_body_sentinel = "RAW-UPSTREAM-BODY-6a1d"
        model_sentinel = "MODEL-NAME-SENTINEL-3b7e"

        ok_opener = FakeOpener(
            response=FakeResponse(json.dumps(xai_payload(text=output_sentinel))),
        )
        ok_result = runner.run_task(
            "xai",
            task_sentinel,
            model=model_sentinel,
            allow_cloud=True,
            log_dir=self.log_dir,
            opener=ok_opener,
            environ={"XAI_API_KEY": key_sentinel},
        )
        self.assertEqual(ok_result["status"], "ok")
        self.assertEqual(ok_result["output"], output_sentinel)

        error_opener = FakeOpener(
            error=http_error(429, f"{raw_body_sentinel} {key_sentinel} {task_sentinel}")
        )
        error_result = runner.run_task(
            "xai",
            task_sentinel,
            model=model_sentinel,
            allow_cloud=True,
            log_dir=self.log_dir,
            opener=error_opener,
            environ={"XAI_API_KEY": key_sentinel},
        )
        self.assertEqual(error_result["status"], "error")
        self.assertEqual(error_result["error_code"], "rate_limited")

        files = sorted(self.log_dir.glob("*.json"))
        self.assertEqual(len(files), 2)
        for path in files:
            raw = path.read_text(encoding="utf-8")
            entry = json.loads(raw)
            self.assertTrue(set(entry) <= ALLOWED_LOG_KEYS, set(entry) - ALLOWED_LOG_KEYS)
            self.assertEqual(set(entry["usage"]), {"input_tokens", "output_tokens"})
            for sentinel in (
                task_sentinel,
                output_sentinel,
                key_sentinel,
                raw_body_sentinel,
                model_sentinel,
            ):
                self.assertNotIn(sentinel, raw)
            self.assertNotIn("message", entry)
            self.assertNotIn("output", entry)
            self.assertNotIn("task", entry)
            self.assertNotIn("model", entry)
        logged = [json.loads(path.read_text(encoding="utf-8")) for path in files]
        error_entries = [entry for entry in logged if entry["status"] == "error"]
        ok_entries = [entry for entry in logged if entry["status"] == "ok"]
        self.assertEqual(len(error_entries), 1)
        self.assertEqual(len(ok_entries), 1)
        self.assertEqual(error_entries[0]["error_code"], "rate_limited")
        self.assertNotIn("error_code", ok_entries[0])

    # 5. Task validation ------------------------------------------------
    def test_invalid_and_empty_tasks_are_rejected(self) -> None:
        bad_tasks = ["", "   ", "\n\t  ", "x" * (providers.MAX_TASK_CHARS + 1), None]
        for index, bad in enumerate(bad_tasks):
            with self.subTest(index=index):
                with self.assertRaises(providers.AgentRouteError) as caught:
                    providers.execute("demo", bad)
                self.assertEqual(caught.exception.code, "invalid_task")
                result = runner.run_task("demo", bad, log_dir=self.log_dir / f"bad-{index}")
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["error_code"], "invalid_task")
                self.assertEqual(result["provider"], "demo")
                self.assertIs(result["simulated"], True)
                self.assertNotIn("output", result)

        boundary = providers.execute("demo", "x" * providers.MAX_TASK_CHARS)
        self.assertEqual(boundary.provider, "demo")

        cli_result = self.run_cli(
            ["run", "--provider", "demo", "--task", "   ", "--log-dir", str(self.log_dir / "cli")]
        )
        self.assertNotEqual(cli_result.returncode, 0)
        self.assertEqual(cli_result.stdout, "")
        error = json.loads(cli_result.stderr)
        self.assertEqual(error["error_code"], "invalid_task")
        self.assertEqual(len(list((self.log_dir / "cli").glob("*.json"))), 1)

    # 6. Cloud gate: --allow-cloud --------------------------------------
    def test_cloud_without_allow_cloud_is_rejected_without_network(self) -> None:
        key = "sk-test-NO-NETWORK-KEY-51ab"
        spy = FakeOpener(response=FakeResponse(json.dumps(xai_payload())))
        result = runner.run_task(
            "xai",
            "Synthetic hello",
            model="grok-test-model",
            allow_cloud=False,
            log_dir=self.log_dir,
            opener=spy,
            environ={"XAI_API_KEY": key},
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error_code"], "cloud_not_allowed")
        self.assertEqual(result["provider"], "xai")
        self.assertIs(result["simulated"], False)
        self.assertEqual(spy.calls, [])
        self.assertNotIn(key, json.dumps(result))
        for log_path in self.log_dir.glob("*.json"):
            self.assertNotIn(key, log_path.read_text(encoding="utf-8"))
            self.assertEqual(json.loads(log_path.read_text(encoding="utf-8"))["error_code"], "cloud_not_allowed")

        cli_result = self.run_cli(
            [
                "run",
                "--provider",
                "xai",
                "--model",
                "grok-test-model",
                "--task",
                "Synthetic hello",
                "--log-dir",
                str(self.log_dir / "cli"),
            ],
            extra_env={"XAI_API_KEY": key},
        )
        self.assertNotEqual(cli_result.returncode, 0)
        self.assertEqual(cli_result.stdout, "")
        self.assertNotIn(key, cli_result.stderr)
        self.assertEqual(json.loads(cli_result.stderr)["error_code"], "cloud_not_allowed")

    # 7. Cloud gate: API key -------------------------------------------
    def test_cloud_with_allow_cloud_but_missing_key_is_rejected_without_network(self) -> None:
        for index, env_map in enumerate(({}, {"XAI_API_KEY": ""}, {"XAI_API_KEY": "   "})):
            with self.subTest(index=index):
                spy = FakeOpener(response=FakeResponse(json.dumps(xai_payload())))
                result = runner.run_task(
                    "xai",
                    "Synthetic hello",
                    model="grok-test-model",
                    allow_cloud=True,
                    log_dir=self.log_dir / f"missing-{index}",
                    opener=spy,
                    environ=env_map,
                )
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["error_code"], "missing_api_key")
                self.assertEqual(spy.calls, [])
                self.assertEqual(len(list((self.log_dir / f"missing-{index}").glob("*.json"))), 1)

        cli_result = self.run_cli(
            [
                "run",
                "--provider",
                "xai",
                "--model",
                "grok-test-model",
                "--task",
                "Synthetic hello",
                "--allow-cloud",
                "--log-dir",
                str(self.log_dir / "cli"),
            ]
        )
        self.assertNotEqual(cli_result.returncode, 0)
        self.assertEqual(cli_result.stdout, "")
        self.assertEqual(json.loads(cli_result.stderr)["error_code"], "missing_api_key")

    # 8. Mocked xAI success --------------------------------------------
    def test_xai_success_request_headers_model_text_and_tokens(self) -> None:
        key = "sk-test-xai-success-7e6a"
        task = "Synthetic task: explain the checklist in one sentence."
        model = "user-configured-grok-model"
        response_text = "Mocked xAI answer for the synthetic task."
        fake = FakeOpener(
            response=FakeResponse(json.dumps(xai_payload(text=response_text, input_tokens=17, output_tokens=9)))
        )
        response = providers.execute(
            "xai",
            task,
            model=model,
            allow_cloud=True,
            opener=fake,
            timeout=12.5,
            environ={"XAI_API_KEY": key},
        )

        self.assertEqual(len(fake.calls), 1)
        request = fake.calls[0]["request"]
        self.assertEqual(fake.calls[0]["timeout"], 12.5)
        self.assertEqual(request.full_url, providers.XAI_URL)
        self.assertEqual(request.full_url, "https://api.x.ai/v1/responses")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(header(request, "Authorization"), f"Bearer {key}")
        self.assertTrue(header(request, "Content-Type").startswith("application/json"))
        self.assertEqual(header(request, "Accept"), "application/json")
        self.assertEqual(sent_json(request), {"model": model, "input": task})

        self.assertEqual(response.provider, "xai")
        self.assertIs(response.simulated, False)
        self.assertEqual(response.output, response_text)
        self.assertEqual(response.usage, {"input_tokens": 17, "output_tokens": 9})

    def test_xai_direct_output_text_and_missing_usage_fields(self) -> None:
        fake = FakeOpener(
            response=FakeResponse(
                json.dumps({"output_text": "Direct output_text field.", "usage": {"input_tokens": 3}})
            )
        )
        response = providers.execute(
            "xai", "Synthetic", model="mock-model", allow_cloud=True, opener=fake, environ={"XAI_API_KEY": "k"}
        )
        self.assertEqual(response.output, "Direct output_text field.")
        self.assertEqual(response.usage, {"input_tokens": 3, "output_tokens": None})

        fake = FakeOpener(response=FakeResponse(json.dumps({"output_text": "No usage here."})))
        response = providers.execute(
            "xai", "Synthetic", model="mock-model", allow_cloud=True, opener=fake, environ={"XAI_API_KEY": "k"}
        )
        self.assertEqual(response.usage, {"input_tokens": None, "output_tokens": None})

        payload = xai_payload()
        payload["usage"] = {"input_tokens": True, "output_tokens": "9"}
        fake = FakeOpener(response=FakeResponse(json.dumps(payload)))
        response = providers.execute(
            "xai", "Synthetic", model="mock-model", allow_cloud=True, opener=fake, environ={"XAI_API_KEY": "k"}
        )
        self.assertEqual(response.usage, {"input_tokens": None, "output_tokens": None})

    # 9. Mocked Ollama success -----------------------------------------
    def test_ollama_success_request_text_and_tokens(self) -> None:
        task = "Synthetic task for the local Ollama mock."
        model = "mock-local-model"
        fake = FakeOpener(
            response=FakeResponse(
                json.dumps(ollama_payload(text="Mocked local answer.", prompt_eval_count=26, eval_count=7))
            )
        )
        response = providers.execute("ollama", task, model=model, opener=fake, timeout=5.0)

        self.assertEqual(len(fake.calls), 1)
        request = fake.calls[0]["request"]
        self.assertEqual(fake.calls[0]["timeout"], 5.0)
        self.assertEqual(request.full_url, providers.OLLAMA_URL)
        self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/chat")
        self.assertEqual(request.get_method(), "POST")
        self.assertIsNone(header(request, "Authorization"))
        self.assertEqual(
            sent_json(request),
            {
                "model": model,
                "messages": [{"role": "user", "content": task}],
                "stream": False,
            },
        )
        self.assertEqual(response.provider, "ollama")
        self.assertIs(response.simulated, False)
        self.assertEqual(response.output, "Mocked local answer.")
        self.assertEqual(response.usage, {"input_tokens": 26, "output_tokens": 7})

        missing_usage = ollama_payload(prompt_eval_count=None, eval_count=None)
        fake = FakeOpener(response=FakeResponse(json.dumps(missing_usage)))
        response = providers.execute("ollama", task, model=model, opener=fake)
        self.assertEqual(response.usage, {"input_tokens": None, "output_tokens": None})

    def test_ollama_cloud_tagged_models_are_rejected_without_network(self) -> None:
        for model in ("some-model:cloud", "qwen:480b-cloud", "model-cloud:latest", "CLOUD"):
            with self.subTest(model=model):
                spy = FakeOpener(response=FakeResponse(json.dumps(ollama_payload())))
                with self.assertRaises(providers.AgentRouteError) as caught:
                    providers.execute("ollama", "Synthetic", model=model, opener=spy)
                self.assertEqual(caught.exception.code, "invalid_model")
                self.assertEqual(spy.calls, [])

    def test_timeout_bounds_and_custom_timeout(self) -> None:
        for value in (0, -1, 301, float("nan"), float("inf"), True, "no"):
            with self.subTest(value=value):
                spy = FakeOpener(response=FakeResponse(json.dumps(ollama_payload())))
                result = runner.run_task("ollama", "Synthetic", model="mock-local-model",
                                         log_dir=self.log_dir, timeout=value, opener=spy)
                self.assertEqual(result["error_code"], "invalid_timeout")
                self.assertEqual(spy.calls, [])
        fake = FakeOpener(response=FakeResponse(json.dumps(ollama_payload())))
        providers.execute("ollama", "Synthetic", model="mock-local-model", opener=fake, timeout=150)
        self.assertEqual(fake.calls[0]["timeout"], 150.0)

    def test_cli_custom_timeout_and_invalid_timeout(self) -> None:
        result = self.run_cli(["run", "--provider", "demo", "--task", "Synthetic", "--timeout", "150", "--log-dir", str(self.log_dir)])
        self.assertEqual(result.returncode, 0)
        result = self.run_cli(["run", "--provider", "demo", "--task", "Synthetic", "--timeout", "nan", "--log-dir", str(self.log_dir)])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stderr)["error_code"], "invalid_timeout")

    # 10. Safe failures, no fallback ------------------------------------
    def test_http_error_statuses_are_mapped_and_redacted(self) -> None:
        key = "sk-test-HTTP-ERROR-KEY-a91f"
        task = "PRIVATE-TASK-HTTP-SENTINEL"
        raw_body = "RAW-SERVER-ERROR-SENTINEL"
        cases = {
            400: "http_error",
            401: "auth_error",
            403: "auth_error",
            429: "rate_limited",
            500: "http_error",
            503: "http_error",
        }
        for status, expected in cases.items():
            with self.subTest(status=status):
                spy = FakeOpener(error=http_error(status, f"{raw_body} {key} {task}"))
                result = runner.run_task(
                    "xai",
                    task,
                    model="mock-model",
                    allow_cloud=True,
                    log_dir=self.log_dir / str(status),
                    opener=spy,
                    environ={"XAI_API_KEY": key},
                )
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["error_code"], expected)
                self.assertEqual(result["provider"], "xai")
                self.assertIs(result["simulated"], False)
                self.assertNotIn("output", result)
                self.assertEqual(len(spy.calls), 1)  # exactly one attempt, no fallback
                serialized = json.dumps(result)
                for sensitive in (key, task, raw_body, "raw-header-value", "raw-reason"):
                    self.assertNotIn(sensitive, serialized)
                log_path = next((self.log_dir / str(status)).glob("*.json"))
                log_text = log_path.read_text(encoding="utf-8")
                for sensitive in (key, task, raw_body, "raw-header-value"):
                    self.assertNotIn(sensitive, log_text)
                self.assertEqual(json.loads(log_text)["error_code"], expected)

    def test_timeout_failures_are_safe_and_not_retried(self) -> None:
        key = "sk-test-TIMEOUT-KEY-b32c"
        failures = [
            TimeoutError("timed out with PRIVATE-TIMEOUT-SENTINEL"),
            socket.timeout("PRIVATE-TIMEOUT-SENTINEL"),
            urllib.error.URLError(TimeoutError("PRIVATE-TIMEOUT-SENTINEL")),
        ]
        for index, failure in enumerate(failures):
            with self.subTest(index=index):
                spy = FakeOpener(error=failure)
                result = runner.run_task(
                    "xai",
                    "Synthetic timeout task",
                    model="mock-model",
                    allow_cloud=True,
                    log_dir=self.log_dir / f"timeout-{index}",
                    opener=spy,
                    environ={"XAI_API_KEY": key},
                )
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["error_code"], "timeout")
                self.assertEqual(result["provider"], "xai")
                self.assertEqual(len(spy.calls), 1)
                serialized = json.dumps(result)
                self.assertNotIn("PRIVATE-TIMEOUT-SENTINEL", serialized)
                self.assertNotIn(key, serialized)
                self.assertEqual(result["usage"], {"input_tokens": None, "output_tokens": None})
                log_text = next((self.log_dir / f"timeout-{index}").glob("*.json")).read_text(encoding="utf-8")
                self.assertNotIn(key, log_text)
                self.assertNotIn("PRIVATE-TIMEOUT-SENTINEL", log_text)

    def test_invalid_json_and_unexpected_shapes_are_safe(self) -> None:
        invalid_json_body = b"{not json PRIVATE-JSON-SENTINEL"
        cases = [
            ("xai", invalid_json_body, "invalid_json"),
            ("xai", b"\xff\xfe\xfa PRIVATE-BYTES", "invalid_json"),
            ("xai", b'["a", "list"]', "invalid_response"),
            ("xai", b"{}", "invalid_response"),
            ("ollama", b"{broken", "invalid_json"),
            ("ollama", json.dumps({"unexpected": True}).encode(), "invalid_response"),
        ]
        for index, (provider_name, body, expected) in enumerate(cases):
            with self.subTest(index=index, provider=provider_name):
                opener = FakeOpener(response=FakeResponse(body))
                kwargs = {"model": "mock-model", "opener": opener}
                if provider_name == "xai":
                    kwargs.update(allow_cloud=True, environ={"XAI_API_KEY": "sk-test-json"})
                result = runner.run_task(
                    provider_name,
                    "Synthetic malformed-response task",
                    log_dir=self.log_dir / f"json-{index}",
                    **kwargs,
                )
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["error_code"], expected)
                self.assertEqual(len(opener.calls), 1)
                self.assertNotIn("PRIVATE-JSON-SENTINEL", json.dumps(result))
                self.assertNotIn("PRIVATE-BYTES", json.dumps(result))
                log_path = next((self.log_dir / f"json-{index}").glob("*.json"))
                self.assertEqual(json.loads(log_path.read_text(encoding="utf-8"))["error_code"], expected)

    def test_network_error_redaction_and_no_cross_provider_fallback(self) -> None:
        failure = urllib.error.URLError(OSError("PRIVATE-NETWORK-SENTINEL"))
        spy = FakeOpener(error=failure)
        result = runner.run_task(
            "ollama",
            "Synthetic task",
            model="mock-local-model",
            log_dir=self.log_dir,
            opener=spy,
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["error_code"], "network_error")
        self.assertEqual(result["provider"], "ollama")
        self.assertIs(result["simulated"], False)
        self.assertEqual(len(spy.calls), 1)
        self.assertNotIn("PRIVATE-NETWORK-SENTINEL", json.dumps(result))
        self.assertNotIn("demo", json.dumps(result["provider"]))

        with self.assertRaises(providers.AgentRouteError) as caught:
            providers.execute("not-a-provider", "Synthetic task")
        self.assertEqual(caught.exception.code, "unsupported_provider")

    def test_cli_xai_error_redacts_key_and_never_falls_back(self) -> None:
        key = "sk-test-CLI-SECRET-9c4d"
        raw_body = "RAW-SERVER-CLI-SENTINEL"
        spy = FakeOpener(error=http_error(401, f"{raw_body} {key}"))
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(providers, "_DEFAULT_OPENER", spy), mock.patch.dict(
            os.environ, {"XAI_API_KEY": key}
        ):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = main(
                    [
                        "run",
                        "--provider",
                        "xai",
                        "--model",
                        "mock-model",
                        "--task",
                        "Synthetic CLI failure task",
                        "--allow-cloud",
                        "--log-dir",
                        str(self.log_dir),
                    ]
                )
        self.assertEqual(code, 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertNotIn(key, stderr.getvalue())
        self.assertNotIn(raw_body, stderr.getvalue())
        error = json.loads(stderr.getvalue())
        self.assertEqual(error["error_code"], "auth_error")
        self.assertEqual(error["provider"], "xai")
        self.assertIs(error["simulated"], False)
        self.assertEqual(len(spy.calls), 1)
        log_path = next(self.log_dir.glob("*.json"))
        log_text = log_path.read_text(encoding="utf-8")
        self.assertNotIn(key, log_text)
        self.assertNotIn(raw_body, log_text)
        self.assertEqual(json.loads(log_text)["error_code"], "auth_error")

    def test_cli_xai_success_with_injected_transport(self) -> None:
        key = "sk-test-CLI-XAI-SECRET-4f2a"
        fake = FakeOpener(response=FakeResponse(json.dumps(xai_payload(text="Synthetic CLI xAI output."))))
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(providers, "_DEFAULT_OPENER", fake), mock.patch.dict(
            os.environ, {"XAI_API_KEY": key}
        ):
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = main(
                    [
                        "run",
                        "--provider",
                        "xai",
                        "--model",
                        "mock-model",
                        "--task",
                        "Synthetic CLI success task",
                        "--allow-cloud",
                        "--log-dir",
                        str(self.log_dir),
                    ]
                )
        self.assertEqual(code, 0, stderr.getvalue())
        self.assertEqual(stderr.getvalue(), "")
        self.assertNotIn(key, stdout.getvalue())
        payload = json.loads(stdout.getvalue())
        self.assertEqual(payload["provider"], "xai")
        self.assertEqual(payload["status"], "ok")
        self.assertIs(payload["simulated"], False)
        self.assertEqual(payload["output"], "Synthetic CLI xAI output.")
        self.assertEqual(payload["usage"], {"input_tokens": 17, "output_tokens": 9})
        self.assertEqual(len(fake.calls), 1)
        log_text = next(self.log_dir.glob("*.json")).read_text(encoding="utf-8")
        self.assertNotIn(key, log_text)
        self.assertNotIn("Synthetic CLI xAI output.", log_text)
        self.assertNotIn("Synthetic CLI success task", log_text)

    def test_redirects_are_blocked_and_target_is_never_contacted(self) -> None:
        target_hits: list[str] = []
        source_hits: list[str] = []

        class TargetHandler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - stdlib naming
                target_hits.append(self.path)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(xai_payload()).encode("utf-8"))

            def log_message(self, format, *args):
                return

        target = ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)
        target.daemon_threads = True
        target_thread = threading.Thread(target=target.serve_forever, daemon=True)
        target_thread.start()
        self.addCleanup(target.server_close)
        self.addCleanup(target.shutdown)

        target_url = f"http://127.0.0.1:{target.server_address[1]}/steal"

        class SourceHandler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - stdlib naming
                length = int(self.headers.get("Content-Length", "0"))
                if length:
                    self.rfile.read(length)
                source_hits.append(self.path)
                self.send_response(302)
                self.send_header("Location", target_url)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, format, *args):
                return

        source = ThreadingHTTPServer(("127.0.0.1", 0), SourceHandler)
        source.daemon_threads = True
        source_thread = threading.Thread(target=source.serve_forever, daemon=True)
        source_thread.start()
        self.addCleanup(source.server_close)
        self.addCleanup(source.shutdown)

        source_url = f"http://127.0.0.1:{source.server_address[1]}/responses"
        with mock.patch.object(providers, "XAI_URL", source_url):
            with self.assertRaises(providers.AgentRouteError) as caught:
                providers.execute(
                    "xai",
                    "Synthetic redirect probe",
                    model="mock-model",
                    allow_cloud=True,
                    timeout=5.0,
                    environ={"XAI_API_KEY": "sk-test-redirect-key"},
                )
        self.assertEqual(caught.exception.code, "redirect_blocked")
        self.assertEqual(len(source_hits), 1)
        self.assertEqual(target_hits, [])
        self.assertNotIn("sk-test-redirect-key", str(caught.exception))

    def test_real_loopback_timeout_is_reported_as_timeout(self) -> None:
        class SlowHandler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - stdlib naming
                time.sleep(0.6)
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(xai_payload()).encode("utf-8"))
                except OSError:
                    pass

            def log_message(self, format, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        slow_url = f"http://127.0.0.1:{server.server_address[1]}/responses"
        started = time.perf_counter()
        with mock.patch.object(providers, "XAI_URL", slow_url):
            with self.assertRaises(providers.AgentRouteError) as caught:
                providers.execute(
                    "xai",
                    "Synthetic timeout probe",
                    model="mock-model",
                    allow_cloud=True,
                    timeout=0.15,
                    environ={"XAI_API_KEY": "sk-test-timeout-key"},
                )
        elapsed = time.perf_counter() - started
        self.assertEqual(caught.exception.code, "timeout")
        self.assertLess(elapsed, 1.5)

    # CLI plumbing ------------------------------------------------------
    def test_cli_help_lists_commands_and_provider_choices(self) -> None:
        help_result = self.run_cli(["--help"])
        self.assertEqual(help_result.returncode, 0)
        self.assertIn("usage: agentroute", help_result.stdout)
        self.assertIn("run", help_result.stdout)

        run_help = self.run_cli(["run", "--help"])
        self.assertEqual(run_help.returncode, 0)
        for provider_name in ("demo", "ollama", "xai"):
            self.assertIn(provider_name, run_help.stdout)
        self.assertIn("--allow-cloud", run_help.stdout)
        self.assertIn("--log-dir", run_help.stdout)
        self.assertIn("4096", run_help.stdout)

        invalid = self.run_cli(
            ["run", "--provider", "other", "--task", "Synthetic", "--log-dir", str(self.log_dir)]
        )
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("invalid choice", invalid.stderr)

    def test_log_write_failure_is_a_safe_command_error(self) -> None:
        blocked_path = self.temp_dir / "not-a-directory"
        blocked_path.write_text("occupied", encoding="utf-8")
        with self.assertRaises(providers.AgentRouteError) as caught:
            runner.run_task("demo", "Synthetic task", log_dir=blocked_path)
        self.assertEqual(caught.exception.code, "log_write_failed")

        result = self.run_cli(
            [
                "run",
                "--provider",
                "demo",
                "--task",
                "Synthetic private task for log failure",
                "--log-dir",
                str(blocked_path),
            ]
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(json.loads(result.stderr)["error_code"], "log_write_failed")
        self.assertNotIn("Synthetic private task for log failure", result.stderr)

    # 11. Static docs page checks (source inspection, not a browser run) -
    def test_docs_page_offline_demo_is_explicitly_simulated_without_network(self) -> None:
        html = (PROJECT_ROOT / "docs" / "index.html").read_text(encoding="utf-8")
        lowered = html.lower()
        self.assertTrue(lowered.startswith("<!doctype html>"))
        self.assertIn('lang="en"', lowered)

        # The demo is local JavaScript, not a model call or an API proxy.
        self.assertIn('id="demo-task"', html)
        self.assertIn('id="demo-run"', html)
        self.assertIn('id="demo-output"', html)
        self.assertIn('data-simulated="true"', html)
        self.assertIn("simulated", lowered)
        self.assertIn("not generated by an ai model", lowered)
        for network_api in ("fetch(", "xmlhttprequest", "sendbeacon", "websocket", "eventsource"):
            self.assertNotIn(network_api, lowered)
        for attr in re.findall(r"\b(?:src|href)\s*=\s*[\"']([^\"']+)[\"']", html, flags=re.IGNORECASE):
            self.assertFalse(
                attr.startswith(("http://", "https://", "//")),
                f"external resource attribute found: {attr}",
            )
        self.assertNotIn("<link", lowered)
        self.assertNotIn("@import", lowered)

        # Both real providers are presented as requiring configuration.
        self.assertIn("127.0.0.1:11434", html)
        self.assertIn("https://api.x.ai/v1/responses", html)
        self.assertGreaterEqual(lowered.count("requires configuration"), 2)
        self.assertIn("python -m unittest discover -s tests -v", html)
        self.assertIn("python -m agentroute run --provider demo", html)


if __name__ == "__main__":
    unittest.main(verbosity=2)

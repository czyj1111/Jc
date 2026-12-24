"""Run orchestration and privacy-preserving metadata logging."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from . import providers
from .providers import AgentRouteError, ProviderResponse, empty_usage


class LogWriteError(AgentRouteError):
    def __init__(self) -> None:
        super().__init__(
            "log_write_failed",
            "Could not write the run metadata file to the requested log directory.",
        )


def _utc_timestamp() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _write_metadata(log_dir: str | Path, metadata: dict[str, Any]) -> Path:
    """Create a new metadata file exclusively; never overwrite an older run."""

    directory = Path(log_dir)
    target = directory / f"{metadata['run_id']}.json"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with open(target, "x", encoding="utf-8") as handle:
            json.dump(metadata, handle, ensure_ascii=True, indent=2, sort_keys=True)
            handle.write("\n")
    except (OSError, ValueError):
        raise LogWriteError() from None
    return target


def run_task(
    provider: str,
    task: Any,
    *,
    log_dir: str | Path,
    model: Any = None,
    allow_cloud: bool = False,
    opener: Any = None,
    timeout: float = providers.DEFAULT_TIMEOUT_SECONDS,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Execute one task, always attempt one metadata log, and return a result.

    A successful result has ``status == "ok"`` and includes ``output``.  A
    failed result has ``status == "error"``, a controlled ``error_code`` and
    a safe ``message``.  Provider errors never fall back to another provider.
    """

    run_id = str(uuid.uuid4())
    simulated = provider == "demo"
    usage = empty_usage()
    output: str | None = None
    status = "error"
    error_code: str | None = None
    error_message: str | None = None
    started = time.perf_counter()

    try:
        response: ProviderResponse = providers.execute(
            provider,
            task,
            model=model,
            allow_cloud=allow_cloud,
            opener=opener,
            timeout=timeout,
            environ=environ,
        )
    except AgentRouteError as exc:
        error_code = exc.code
        error_message = exc.message
    except Exception:
        # Last-resort redaction: never let an unexpected traceback expose
        # request data, credentials or raw upstream content.
        error_code = "internal_error"
        error_message = "The run failed unexpectedly."
    else:
        simulated = response.simulated
        output = response.output
        usage = {
            "input_tokens": response.usage.get("input_tokens"),
            "output_tokens": response.usage.get("output_tokens"),
        }
        status = "ok"

    duration_ms = max(0, int((time.perf_counter() - started) * 1000))

    metadata: dict[str, Any] = {
        "provider": provider,
        "status": status,
        "simulated": simulated,
        "duration_ms": duration_ms,
        "usage": usage,
        "run_id": run_id,
        "timestamp": _utc_timestamp(),
    }
    if error_code is not None:
        metadata["error_code"] = error_code

    _write_metadata(log_dir, metadata)

    if status == "ok":
        return {
            "provider": provider,
            "status": "ok",
            "simulated": simulated,
            "output": output,
            "duration_ms": duration_ms,
            "usage": usage,
            "run_id": run_id,
        }
    return {
        "provider": provider,
        "status": "error",
        "simulated": simulated,
        "error_code": error_code,
        "message": error_message,
        "duration_ms": duration_ms,
        "usage": usage,
        "run_id": run_id,
    }

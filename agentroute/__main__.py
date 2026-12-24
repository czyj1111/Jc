"""Command-line entry point for ``python -m agentroute``."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from .providers import AgentRouteError, PROVIDERS, DEFAULT_TIMEOUT_SECONDS
from .runner import run_task


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agentroute",
        description=(
            "AgentRoute Lite: explicitly route one text task to a deterministic "
            "offline demo, local Ollama, or the xAI Responses API."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version="agentroute-lite 0.1.0",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run",
        help="Run one text task with exactly one provider.",
        description=(
            "Run one text task. There is no automatic fallback between providers. "
            "Metadata logs contain no task text, model output, or API keys."
        ),
    )
    run_parser.add_argument(
        "--provider",
        required=True,
        choices=PROVIDERS,
        help="Provider to use: demo (simulated), ollama (local), or xai (cloud).",
    )
    run_parser.add_argument(
        "--task",
        required=True,
        help="Task text to send (1 to 4096 characters after trimming).",
    )
    run_parser.add_argument(
        "--model",
        default=None,
        help="User-configured model name; required for ollama and xai.",
    )
    run_parser.add_argument(
        "--allow-cloud",
        action="store_true",
        help="Explicitly allow a request to the fixed xAI endpoint (also needs XAI_API_KEY).",
    )
    run_parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="HTTP timeout in seconds; positive, up to 300 (default 30).",
    )
    run_parser.add_argument(
        "--log-dir",
        required=True,
        help="Directory where one new metadata JSON file is written per run.",
    )
    return parser


def _print_json(payload: dict, *, stream) -> None:
    # ASCII-only JSON keeps stdout/stderr safe on legacy Windows code pages.
    print(json.dumps(payload, ensure_ascii=True, separators=(",", ":")), file=stream)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command != "run":
        parser.print_help()
        return 2

    try:
        result = run_task(
            args.provider,
            args.task,
            model=args.model,
            allow_cloud=args.allow_cloud,
            log_dir=args.log_dir,
            timeout=args.timeout,
        )
    except AgentRouteError as exc:
        _print_json(
            {
                "provider": args.provider,
                "status": "error",
                "simulated": args.provider == "demo",
                "error_code": exc.code,
                "message": exc.message,
            },
            stream=sys.stderr,
        )
        return 1
    except KeyboardInterrupt:
        _print_json(
            {
                "provider": args.provider,
                "status": "error",
                "simulated": args.provider == "demo",
                "error_code": "interrupted",
                "message": "The run was interrupted.",
            },
            stream=sys.stderr,
        )
        return 130

    if result.get("status") == "ok":
        _print_json(
            {
                "provider": result["provider"],
                "status": "ok",
                "simulated": result["simulated"],
                "output": result["output"],
                "duration_ms": result["duration_ms"],
                "usage": result["usage"],
                "run_id": result["run_id"],
            },
            stream=sys.stdout,
        )
        return 0

    _print_json(
        {
            "provider": result["provider"],
            "status": "error",
            "simulated": result["simulated"],
            "error_code": result["error_code"],
            "message": result["message"],
            "duration_ms": result["duration_ms"],
            "usage": result["usage"],
            "run_id": result["run_id"],
        },
        stream=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

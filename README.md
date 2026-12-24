# AgentRoute Lite

**One text task, one explicit route.** AgentRoute Lite is a small, open-source
Python command-line tool for sending a text task to exactly one of three
providers: a deterministic offline demo, a local Ollama model, or xAI Grok.
It records privacy-preserving run metadata and never silently falls back to a
different provider.

This is a **new project and first MVP**, not a finished agent platform. It is
independent and is not affiliated with or endorsed by xAI or Ollama.

> **Honest status for this release (2026-12-25, Australia/Sydney)**
>
> - The offline `demo` works with no key and is **simulated** (`simulated: true`);
>   it is not an AI-generated result.
> - The `xai` Grok Responses API adapter is implemented and verified only with
>   mocked HTTP responses. **No live xAI / Grok request was made for this
>   release.** Live cloud use and real Grok output are not verified.
> - The `ollama` adapter is implemented and verified with mocked HTTP responses.
>   Two initial live calls timed out at 30 seconds. An independent retry with
>   a 150-second timeout succeeded on an existing local model; see [Verification status](#verification-status).
> - This is a review-gated initial release. No program application has been submitted or approved.
>   See [evidence/review-summary.md](evidence/review-summary.md) for validation details.

## What it does

| Provider | What happens | Required configuration | Status in this release |
| --- | --- | --- | --- |
| `demo` | Deterministic offline text, clearly labelled `simulated: true` | None | Works offline; tested and captured in the evidence |
| `ollama` | `POST http://127.0.0.1:11434/api/chat` with `stream: false` | A running local Ollama and a locally pulled model name passed as `--model` | Mock-tested; independent local live call succeeded |
| `xai` | `POST https://api.x.ai/v1/responses` with a Bearer key | `--model MODEL`, explicit `--allow-cloud`, and `XAI_API_KEY` in the environment | Mock-tested; **no live cloud call made** |

The only dependencies are the Python standard library. There is no package to
install, no model to download, no GUI backend, no database, no multi-user
support, no cost calculation, no tool/agent execution, and no remote command
execution.

## Requirements

- Python **3.10 or newer** (this release was tested on Python 3.11.9 and 3.12).
- Run commands from the project root so `python -m agentroute` can import the
  package. Installing the project is optional and not required.
- No third-party packages. No API key is needed for `demo` or for a loopback
  `ollama` call.

## Quick start

```sh
python -m agentroute --help

python -m agentroute run --provider demo --task "Summarize a maintenance checklist" --log-dir evidence/demo

python -m unittest discover -s tests -v
```

The demo prints one JSON object to stdout, exits `0`, and writes one new
metadata file under `evidence/demo/`. Use your own `--log-dir` if you do not
want to add files to the evidence folder.

Real providers need their own configuration and are never selected for you:

```sh
# Local Ollama: pass the name of a model you already have locally.
python -m agentroute run --provider ollama --model MODEL --task "Say hello" --timeout 150 --log-dir runs

# xAI: set XAI_API_KEY in your environment first, then opt in explicitly.
python -m agentroute run --provider xai --model MODEL --task "Say hello" --allow-cloud --log-dir runs
```

Replace `MODEL` with your own configured model name; AgentRoute Lite does not
guess which models are available. `XAI_API_KEY` must be set in the environment,
not passed as a command-line argument. Do not put secrets in task text.

More detail: [docs/quickstart.md](docs/quickstart.md),
[docs/architecture.md](docs/architecture.md), [docs/SECURITY.md](docs/SECURITY.md),
and the static homepage [docs/index.html](docs/index.html).

## Command-line interface

```text
python -m agentroute --help
python -m agentroute run --provider {demo,ollama,xai} --task TEXT --log-dir DIR [--model MODEL] [--allow-cloud] [--timeout SECONDS]
```

- `--provider` accepts only `demo`, `ollama` or `xai`. There is no automatic
  cross-provider fallback. A failed run keeps the provider you chose.
- `--task` is required, must be non-empty after trimming, and is limited to
  **4096 characters**. Over-long tasks are rejected before any request.
- `--model` is required and must be non-empty for `ollama` and `xai`. It is
  ignored for `demo`. Model names containing control characters, and Ollama
  model names with cloud-tag components (such as `:cloud` or `-cloud`) are rejected.
  Confirm Ollama itself is using a local model; loopback alone is not a guarantee of local inference.
- `--allow-cloud` is an explicit opt-in required for `xai`; it is not needed for
  `demo` or local `ollama`.
- `--timeout` is the HTTP request timeout in seconds (default 30; positive, at most 300).
  Slow local models may need a longer timeout.
- `--log-dir` is required. Each run creates one fresh `uuid4.json` metadata file
  there; an existing file is never overwritten.

`--help` for `run` also displays these options. Missing arguments, an unknown
provider or an invalid value produce a non-zero exit code.

## Output contract

A successful run writes **exactly one JSON object to stdout** and exits `0`.
Fields include at least:

```json
{
  "provider": "demo",
  "status": "ok",
  "simulated": true,
  "output": "...",
  "duration_ms": 0,
  "usage": {"input_tokens": null, "output_tokens": null},
  "run_id": "uuid"
}
```

This is the **actual captured result** for the synthetic task in
[examples/example-task.txt](examples/example-task.txt), pretty-printed from
[evidence/demo-result.json](evidence/demo-result.json). It is a simulated demo
result, not AI output; `run_id` identifies the captured run and will differ on
a new run.

```json
{
  "provider": "demo",
  "status": "ok",
  "simulated": true,
  "output": "[SIMULATED DEMO - not generated by an AI model]\nThis deterministic offline placeholder shows the AgentRoute output shape.\nTask preview: Create a three-step weekly maintenance checklist for a community bike worksho...\nTask stats: 20 words, 128 characters, 1 non-empty lines.\nSuggested checklist:\n1. Confirm the task's scope and constraints.\n2. Break the work into small, verifiable steps.\n3. Record the outcome and any follow-up items.\n",
  "duration_ms": 0,
  "usage": {
    "input_tokens": null,
    "output_tokens": null
  },
  "run_id": "4b624ec2-633b-4f17-8933-78a56d1ca282"
}
```

- `simulated` is `true` only for `demo`; real providers report `false`.
- For `ollama`, `usage.input_tokens` comes from `prompt_eval_count` and
  `usage.output_tokens` from `eval_count`.
- For `xai`, token counts come from the Responses API `usage.input_tokens` and
  `usage.output_tokens`. A value is a number only when the provider returned a
  valid non-negative integer; otherwise it is `null`.
- `duration_ms` is a non-negative integer measured around provider execution.
- **No precise cost is calculated or stored.** This version only records
  available token usage; billing and cost remain with the user's provider
  account.

On failure, **stdout is empty**, a safe error JSON object is written to stderr,
and the exit code is non-zero:

```json
{"provider":"xai","status":"error","simulated":false,"error_code":"cloud_not_allowed","message":"The xAI provider requires the explicit --allow-cloud flag.","duration_ms":0,"usage":{"input_tokens":null,"output_tokens":null},"run_id":"..."}
```

That failure example is illustrative (the `run_id` and timing vary). Controlled
`error_code` values include `invalid_task`, `invalid_model`,
`unsupported_provider`, `invalid_timeout`, `cloud_not_allowed`, `missing_api_key`, `auth_error`,
`rate_limited`, `redirect_blocked`, `timeout`, `network_error`,
`invalid_json`, `invalid_response`, `response_too_large`, `http_error`,
`log_write_failed` and `internal_error`. Error messages are authored by this
project; raw server bodies, raw headers, exception text, task text and API
keys are not echoed. A failure still writes one metadata log when the log
location is writable.

## Metadata log and privacy

Every run writes **one** new JSON file `uuid4.json` in `--log-dir`. The file
contains only controlled metadata:

```json
{
  "duration_ms": 0,
  "provider": "demo",
  "run_id": "4b624ec2-633b-4f17-8933-78a56d1ca282",
  "simulated": true,
  "status": "ok",
  "timestamp": "2026-12-24T14:25:03Z",
  "usage": {"input_tokens": null, "output_tokens": null}
}
```

An error log adds only `error_code`; it does not contain the error message.
The log **never contains the task text, model answer, model name, API key,
raw server error, Authorization header, or other request/response content**.
stdout does contain the answer so the caller can use it; stdout is for the
caller to keep or discard. See [docs/SECURITY.md](docs/SECURITY.md) for the
full handling guidance.

## Verification status

This is the real status of the delivered workspace on 2026-12-25
(Australia/Sydney). Full raw output is in [evidence/test-results.txt](evidence/test-results.txt).

| Check | Result | Evidence |
| --- | --- | --- |
| Byte-compile check (`compileall`) | Passed, exit 0 | [evidence/test-results.txt](evidence/test-results.txt) |
| `unittest` suite | **24 tests, all passed** | [evidence/test-results.txt](evidence/test-results.txt) |
| Offline `demo` command | Passed, exit 0, `simulated: true` | [evidence/demo-result.json](evidence/demo-result.json) |
| xAI adapter, mocked HTTP | Passed: URL/header/model/body/text/usage, 401/403/429/5xx, timeout, bad JSON, redirect refusal | [tests/test_agentroute.py](tests/test_agentroute.py) |
| xAI live / real Grok | **Not executed** (cloud calls are out of scope for this task) | No live evidence exists |
| Ollama adapter, mocked HTTP | Passed: loopback URL/body/text/usage, timeout, bad JSON | [tests/test_agentroute.py](tests/test_agentroute.py) |
| Ollama live | **Succeeded on an existing local model** (150 s request timeout; 82.736 s elapsed). Two earlier 30 s attempts timed out. | [evidence/ollama-audit/](evidence/ollama-audit/) and [evidence/ollama-live/](evidence/ollama-live/) |
| Docs page offline demo | Source-checked: simulated labels, no external resource links, no network APIs in source | `test_docs_page_offline_demo_is_explicitly_simulated_without_network`; **not browser-tested** |

Notes on the optional live Ollama attempt: the local service reported version
`0.40.25`, and the selected model (`muse-glimmer-1.5:30b-q6-k`) was confirmed
local before use (GGUF on the `llamacpp` runner, no cloud tag, no remote host
or remote model field in `/api/show`). The synthetic prompt was
`Reply with exactly the single word: hello`. Both calls returned the controlled
`timeout` error after about 30 seconds; no model output was produced. The two
metadata files are kept. No model was downloaded and no private text was sent.
During independent review the same local model was verified as GGUF without remote model/host markers. The 150-second timeout retry returned `hello` (82.736 s, 160 input tokens, 149 output tokens). The raw result and metadata from the successful synthetic probe are in [evidence/ollama-audit/](evidence/ollama-audit/). No cloud request was made.

The automated suite uses only the standard-library `unittest`/`unittest.mock`,
in-process fake openers, and short-lived `127.0.0.1` loopback servers. It does
not contact xAI or the public internet. It covers deterministic simulated demo,
CLI JSON/exit behavior, unique non-overwriting logs, metadata redaction, task
validation, both cloud gates, mocked xAI and Ollama success, HTTP/timeout/
invalid-JSON safety, API-key non-disclosure, no cross-provider fallback, real
loopback redirect refusal and timeout, and static docs-source checks. It does
**not** constitute a live Grok test.

## Scope and non-goals

In scope for this MVP: one text task, three explicit providers, safe HTTP
handling, privacy-preserving run metadata, tests, and static documentation.

Deliberately out of scope: GUI backend, database, multi-user accounts, billing,
trading, streaming, automatic fallback, cost estimates, remote commands,
agent/tool execution, model downloads, and any claim of official eligibility or
approval. The xAI request body is the official Responses API shape
(`{"model": ..., "input": ...}`); output is read from `output` items of type
`message` whose content has type `output_text`, with a fallback for a direct
top-level `output_text` string. Cloud model names are configured by the user;
no model availability is guessed.

## Files

| Path | Purpose |
| --- | --- |
| [agentroute/](agentroute/) | Standard-library package: providers, runner, CLI |
| [tests/test_agentroute.py](tests/test_agentroute.py) | 24 real `unittest` tests |
| [examples/example-task.txt](examples/example-task.txt) | Synthetic task used for the captured demo |
| [docs/index.html](docs/index.html) | Offline-capable static project page for GitHub Pages or similar hosting |
| [docs/quickstart.md](docs/quickstart.md) | Setup, commands, output and troubleshooting |
| [docs/architecture.md](docs/architecture.md) | Components, flows, error handling and trust boundaries |
| [docs/SECURITY.md](docs/SECURITY.md) | Threat model, secret handling and limitations |
| [docs/roadmap.md](docs/roadmap.md) | Honest current state and future options, not completed claims |
| [evidence/review-summary.md](evidence/review-summary.md) | Public independent review and real validation results |
| [scripts/collect_evidence.py](scripts/collect_evidence.py) | Re-runs compile, tests, help and the demo to regenerate the two evidence files |
| [LICENSE](LICENSE) | MIT License, copyright AgentRoute Lite contributors |

## Reproduce the evidence

From the project root:

```sh
python -m compileall -q agentroute tests scripts
python -m unittest discover -s tests -v
python -m agentroute run --provider demo --task "Summarize a maintenance checklist" --log-dir evidence/demo
```

Or regenerate the captured evidence with the helper (local processes only, no
network, no API key; it rewrites `evidence/test-results.txt` and
`evidence/demo-result.json` and adds a new metadata log in `evidence/demo/`):

```sh
python scripts/collect_evidence.py
```

## License

MIT License. Copyright (c) 2026 AgentRoute Lite contributors. See
[LICENSE](LICENSE).

## Project status

This is a new independent MVP. Mock coverage is not proof of live Grok use,
production readiness, adoption, or eligibility for any developer program.

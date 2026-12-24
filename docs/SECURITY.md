# Security

AgentRoute Lite is a small local CLI MVP. This document describes what it does
to reduce risk, what it explicitly does not protect against, and how to report
a problem.

## Supported versions

| Version | Status |
| --- | --- |
| 0.1.x (this MVP) | Receives security fixes on a best-effort basis during review |

## Reporting a vulnerability

Use the repository's private vulnerability reporting or security advisory
channel if available; otherwise contact the maintainer privately. Do not post
secrets in a public issue. No personal email address is provided here. Include steps to reproduce using
synthetic data only; never include a real API key or private task text.

## Security model and data flow

- **Provider choice is explicit.** Only `demo`, `ollama` and `xai` exist. A
  failure in one provider is returned as a failure; it is never retried through
  another provider.
- **Cloud is fail-closed.** The xAI path constructs no request unless
  `--allow-cloud` is passed and `XAI_API_KEY` is set to a non-blank value in the
  process environment. Both checks happen before URL/request creation. With no
  flag or no key the command exits non-zero without network access.
- **Local means loopback.** The Ollama endpoint is the fixed constant
  `http://127.0.0.1:11434/api/chat`. Ollama model names containing cloud-tag components such as
  `:cloud` and `-cloud` are rejected before a request. The user is responsible for
  confirming that the selected model is actually local; AgentRoute Lite does
  not download models and cannot inspect every possible Ollama server
  configuration.
- **Endpoints are not configurable.** There is no CLI flag or environment
  variable to redirect either real provider to another host. Tests patch the
  URL constant only inside the test process to talk to short-lived loopback
  servers.

## API keys and secrets

- The xAI key is read from the `XAI_API_KEY` environment variable at the moment
  the gated xAI call is made. It is not accepted as a command-line argument, not
  persisted, and not included in run results, logs, error messages or test
  fixtures.
- The key appears only in the `Authorization: Bearer <key>` request header to
  the fixed HTTPS xAI endpoint. That request uses the standard library's
  default TLS certificate verification.
- Raw HTTP error responses and headers are closed/discarded. Error messages are
  fixed project-authored strings containing at most a numeric HTTP status.
  Raw server bodies, raw exception text, request headers and task content are
  never echoed in failure output. The runner also maps unexpected exceptions to
  a generic `internal_error`.
- The automated tests inject fake keys such as `sk-test-...` and assert they do
  not appear in logs, results or error output; those are test sentinels, not
  real credentials.
- **Limits:** any same-user process that can read your environment or memory may
  be able to read the key. Shell history, terminal scrollback, process
  supervisors and environment dumps are outside the tool's control. Do not put
  keys in `--task`, source files, docs, screenshots or bug reports. Rotate a key
  immediately if it is exposed. Environment proxies are ignored by design
  (`ProxyHandler({})`) so the key is not sent through a configured proxy.

## HTTP hardening

Implemented in `agentroute/providers.py` and covered by tests:

- Fixed endpoint URLs; `POST` only; JSON request body.
- 30-second timeout per request by default; configurable to a positive finite value of at most 300 seconds.
- Response size cap of 2 MiB (`MAX_RESPONSE_BYTES`); larger responses become
  `response_too_large`.
- Redirects refused at the handler level (`redirect_blocked`), including 3xx
  responses without a usable `Location`; the `Authorization` header cannot be
  forwarded to another origin. A loopback redirect test confirms a redirect
  target receives no request.
- Environment proxies ignored via an empty `ProxyHandler({})`.
- Default HTTPS certificate verification; no custom unverified TLS context.
- One attempt per run; no retry loops, no streaming, no background threads.
- Controlled error codes for 401/403 (`auth_error`), 429 (`rate_limited`),
  other non-2xx (`http_error`), timeout, network/TLS/protocol failures,
  invalid UTF-8/JSON, unexpected JSON shape and missing output text.
- Provider response is parsed as data only; it is never evaluated, executed,
  treated as a command or used in file paths/URLs.
- Task length is capped at 4096 characters and must be non-empty after trim.
  Task text is JSON-encoded and only placed in the provider request body (or
  the deterministic local demo output). It is never passed to a shell.

Not in scope of the hardening: certificate pinning, a custom CA store, DNS
pinning, obfuscation of the key in process memory, upstream provider-side
retention/abuse handling, or protection from a compromised Python interpreter
or malicious code in your own environment. Standard library dependencies are
trusted as shipped with Python.

## Prompt and response privacy

- **Demo:** entirely local. The output repeats a short preview of the task
  (first line, truncated to 80 characters) so the simulated output is useful;
  that is printed to stdout, not written to the metadata log.
- **Ollama:** the trimmed task and chosen model name are sent to the fixed
  loopback endpoint. If your Ollama installation is configured to use remote
  runners or cloud models, that is outside this tool's guarantee; use a model
  you have confirmed is local and avoid cloud-tagged names (which are blocked).
- **xAI:** the trimmed task, model name and API key are sent to
  `https://api.x.ai/v1/responses` only when both gates pass. The task and
  response are then subject to xAI's terms and data practices. Do not send
  secrets or personal data in a task unless you intend to share them with that
  provider. This project has not made a live xAI call in this release.
- **Browser demo:** local deterministic JavaScript only. Its source contains no
  network API calls, no external resource attributes and a restrictive inline
  Content-Security-Policy. It does not store data in cookies or browser
  storage. This was verified by source inspection, not a browser security
  audit.

## Metadata logs

Each run attempts to write one JSON file `<log-dir>/<uuid4>.json` using
exclusive create mode. The allowed keys are:

`provider`, `status`, `simulated`, `duration_ms`, `usage`, `run_id`,
`timestamp`, and (on failure only) `error_code`.

The log intentionally contains **no** task text, model output, model name, API
key, Authorization header, raw server body, raw exception, or error message.
Failure logs still record the provider and controlled error code so local
audits and tests can verify behavior. The stdout result does contain the model
answer (and the demo output contains a task preview); stdout is the caller's
responsibility to keep, display or discard.

Limits:

- Logs are plain files, not encrypted, not signed and not tamper-evident. Their
  directory permissions and backups are the owner's responsibility. They reveal
  run timing and token usage metadata.
- A log write failure returns the controlled error `log_write_failed` with a
  non-zero exit and does not print a success object. If the provider call had
  already happened, its output is not printed on that failure path.
- The tool does not delete or rotate logs; remove the `--log-dir` contents
  yourself when no longer needed.

## Dependencies and supply chain

- Runtime: Python 3.10+ standard library only. No pip dependencies, no vendored
  code, no model downloads, no CDN assets, no telemetry.
- Tests: standard library only, with in-process fakes and short-lived
  `127.0.0.1` servers. They do not contact xAI or the public internet.
- `pyproject.toml` lists setuptools only as an optional build backend for
  packaging; installation is not required to run from a checkout. No build or
  install step was needed for verification.
- No GitHub Actions, webhooks, release publishing or deployment automation has
  been created or executed.

## Known threats and limitations

| Threat | Current handling |
| --- | --- |
| Accidental cloud spend / cloud call without consent | Both `--allow-cloud` and `XAI_API_KEY` required; missing either fails before request; no fallback |
| API key leaked via logs or errors | Key never logged; errors redacted; tests assert non-disclosure |
| Redirect forwards Bearer header to another host | Redirect handler refuses all redirects; test confirms target not contacted |
| Proxy environment reroutes request | Empty proxy handler bypasses environment proxies |
| Hanging provider socket | Bounded configurable timeout, one attempt, controlled `timeout` error |
| Huge or malformed response | 2 MiB read cap; strict UTF-8/JSON parse; generic `invalid_json` / `invalid_response` |
| Prompt/log injection into files | Log name is UUID only; metadata values come from controlled code; task/output never written to log |
| Private task text in logs | Task and output are excluded from logs; stdout is caller-managed |
| Run overwrites older audit entry | Exclusive create on a fresh UUID file name |
| Ollama cloud model via local proxy | Cloud-tag components rejected; user must confirm chosen model is local |
| Leak via unexpected traceback | Runner converts unexpected provider exceptions to `internal_error` with generic message |
| Public release includes local junk or secrets | `.gitignore` excludes caches, runs, `.acl-recovery`; reviewer allow-list review is required before publication |

## Release and review checklist

Before publishing: (1) re-run `python -m unittest discover -s tests -v` and the
compile check; (2) scan the candidate files for secrets and unexpected external
URLs; (3) include only reviewed project files, not `.acl-recovery/`,
`__pycache__/`, `runs/` or any local diagnostic output; (4) confirm that no live
cloud claim is made; (5) publish from the reviewed revision and verify the
public site and repository URLs separately. This development run performed no
publication, deployment, account creation or application submission.

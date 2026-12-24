# Roadmap and current state

This roadmap separates what exists and was actually verified from what is still
only planned. It is not a promise of dates, funding, adoption or program
eligibility.

## Current state — v0.1.0 MVP (2026-12-25, Australia/Sydney)

Implemented and locally verified:

- Explicit provider routing for exactly `demo`, `ollama` and `xai`, with no
  automatic cross-provider fallback.
- Deterministic offline demo with `simulated: true` and a clear
  not-AI-generated label.
- xAI Responses API adapter (fixed URL, Bearer header, `model` + `input` body,
  `output_text` extraction, usage parsing, configurable timeout (30 s default), redirect and proxy
  refusal, safe redacted errors). Verified with mocked HTTP only.
- Ollama adapter (fixed loopback URL, non-streaming chat body, `message.content`,
  `prompt_eval_count` / `eval_count`, timeout, safe errors). Verified with mocked HTTP and one successful independent live local probe.
- Cloud opt-in gate (`--allow-cloud` plus `XAI_API_KEY`), task validation up to
  4096 characters, user-supplied model names.
- One fresh UUID-named metadata file per run containing only provider, status,
  simulated, duration, usage, run_id, timestamp and optional error_code. No
  task text, model answer, model name, API key or raw server error.
- A 24-test standard-library `unittest` suite, compile check and real demo
  capture. Raw transcript: `evidence/test-results.txt`.

Existing but only partially verified:

- Static `docs/index.html` homepage: source-checked for simulated labels and
  absence of network APIs/external resources; **not browser-rendered or
  deployed** yet.

Not achieved or not verified:

- No live xAI / Grok API request, no real Grok output, no Grok Build artifact.
  The cloud path is protocol-complete and mock-tested only.
- Two initial local attempts timed out at 30 s. An independent live probe with a 150 s timeout succeeded; see `evidence/ollama-audit/`. More models and hardware remain untested.
- No adoption, user counts, funding, or production history is claimed.
- No official eligibility determination, approval, or application submission.

## Next 30 days — planned, not done

These are candidate plans to be revisited with the reviewer/owner after the
current MVP is reviewed. They are not claims of completed work.

1. **Live integration validation, with explicit permission and real credentials**
   (not part of this offline delivery): run one small synthetic xAI Responses
   API call with a configured model, compare the real response shape against
   the mock-based tests, and record only non-sensitive evidence. Separately
   test other installed local models with the configurable timeout. Update the honest status only after evidence exists.
2. **Documentation and test strengthening**: add regression coverage from any
   real-response differences, document model selection clearly, keep the
   security/threat notes current, and continue improving bounded configuration.
3. **Review-gated publication**: security/file review by the supervisor, then
   an allow-listed upload to a public empty repository, GitHub Pages (or
   equivalent) deployment of `docs/`, and verification of public URLs.
4. **Developer feedback**: once public, invite a small number of developers to
   try the offline demo and (with their own keys/models) the adapters; record
   real feedback only if it happens. No adoption is assumed.
5. **Application review**: re-check the official program page and form after
   login, confirm whether the program expects existing real Grok development
   evidence, and only then decide whether to submit. If real Grok development
   evidence is required, current status is **not met**. A possible optional
   path is to use the official free Grok Build offering to make a real small
   change and retain genuine evidence, then re-review before any application.

## Explicit non-goals for now

No GUI backend, database, multi-user accounts, trading, billing/cost
estimation, remote command or autonomous tool execution, model downloads,
third-party dependencies, or silent cloud fallback. No new provider should be
added without keeping the explicit-routing, no-fallback and metadata
minimization guarantees tested.

## Review gates

- Publication of source, site or application materials requires supervisor
  review and the owner's explicit action; this development run did none of it.
- Any statement about Grok usage must distinguish **mocked protocol tests**
  from **live Grok usage**. The current release has only the former.
- Any program eligibility or approval statement must be based on the current
  official terms and verified account, not on this draft.

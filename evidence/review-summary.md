# Independent release review

Date: 2026-12-25 (Australia/Sydney). Version 0.1.0.

- Original development run: Python 3.11.9 on Windows, 22/22 tests passed, compile check and offline demo succeeded. The untouched original transcript is `original-test-results.txt`.
- Independent review: original 22/22 tests passed again; added bounded configurable request timeout (30 seconds default, maximum 300) and two regression tests; strengthened Ollama cloud-tag rejection; fixed simulated browser demo character counting; evidence helper now preserves earlier run logs. The final 24/24 tests, compile check and reproducible offline demo passed in an independent Python 3.12 environment. See `test-results.txt` and `demo-result.json`.
- Actual local model probe: two original 30-second attempts timed out. The reviewer confirmed an existing local GGUF model had no remote model/host marker, then ran the same Ollama adapter with a 150-second timeout and a synthetic prompt. It succeeded with output `hello`, elapsed 82.736 seconds, reported 160 input and 149 output tokens, exit code 0. Captured result and metadata: `ollama-audit/`. Local Ollama is not a guarantee of local inference if the user configures a remote runner; confirm your own model and service.
- xAI: only mocked HTTP success and failure handling have been tested; no live Grok API request was made and no real key was used.
- Release scope: source, public documentation, MIT license, standard-library tests, static HTML, synthetic evidence. Private handoff/application material, Windows permission recovery diagnostics, credentials, caches and unrelated repositories were excluded.
- No adoption, funding, production readiness, developer-program eligibility or approval is claimed.

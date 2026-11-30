# OpenVault 400 vs green tests -- 2026-09-13

keywords: [openvault, 400, google, primary, hop_rejected, non_retryable, groq, openrouter, crew]
main_idea: Pytest of classify_attempt is green. Live OV PID from 2026-09-11 still kills the job on hop 400/404. Precheck /models ok is not chat. Google was role=primary so one 400 never reached OpenRouter.

cite: docs/subagents_findings/2026-09-11_crew-health-chip-ov400.md

## Tests (this tick)

OpenMW `.venv`:

- `test_http_400_continues_to_next_hop`
- `test_google_studio_400_does_not_kill_the_job`
- `test_proxy_400_then_backup_succeeds`
- plus 429 backup

5 passed in 1.03s.

Crew `.venv`: `test_chat_retries_after_missing_base_url` + `test_chat_retries_after_google_400` -- 2 passed.

Disk now: `check_fallback_error(400)` is `hop_rejected` / should_fallback True. Proxy 400 then backup must 200.

## Why live Crew still 400

OV pid 43940 started 2026-09-11 16:30. `openmw console --port 5000`. Does not load today's `attempt.py`.

Live policy still: first hop HTTP 400 or 404 -> `openvault_non_retryable` / job=dead.

Precheck ok is GET /models. Google chat completions 400 (wrong model / tools / budget). That is hop-specific, not "APIs down".

Role order is primary, backup, cheap, free. Google AI Studio was **primary**, so Groq/OpenRouter never ran.

Also on the live process:

- OPENROUTER_API_KEY parked `credits_exhausted` (6h in-memory)
- Mistral 422 is correctly dead even on disk
- Groq 400 on Crew's charter+tools payload (tiny direct `/v1/chat/completions` ping was 200 `gpt-oss-120b`)
- Cerebras 402 quota then Ollama 404 used to kill the rest

## Live vault edits (no second OV)

Did not restart :5000 (RAM ~0.4 GB; restart reseals). Demoted/disabled hops that were first and 400/404:

- Google AI Studio: primary -> free, then disabled
- GOOGLE_API_KEY disabled
- LiteLLM backup disabled (connect fail)
- Mistral disabled (422)
- Ollama local disabled (404)

Groq re-enabled. OpenRouter still parked until process restart.

## Next when RAM >= 2 GB

1. Restart the one OpenVault (`openmw console --port 5000 ...`). Unseal. Do not start a second :5000.
2. Then 400/404 walk the chain. Re-enable Google if you want it as a later hop, not primary.
3. Crew Python retry (`disable_hops_from_details`) needs Crew restart too.

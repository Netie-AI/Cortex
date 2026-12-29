# DMS Changelog

Agents append one section per shipped feature. Sequential build log.

## CREW-FREEROUTE-TOOL-STREAM -- 2026-12-28

Crew `PATH_FREEROUTE` forwards a forced `tool` and `stream_cb` through
the FreeRoute core (`integrations/freeroute.py`) without rewriting the
#215 OpenVault adapter. Forced `tool` is OpenAI
`tool_choice: {type: function, function: {name}}`. HTTP 400/422 that
names `tool_choice` as unsupported (Sonnet 5.6 / Opus 5.6) retries once
without the force. `stream_cb` is invoked with the full reply text when
OpenVault is not streamed. The direct litellm path is unchanged.

Tests: `tests/test_crew_freeroute_tool_and_stream.py`.

## CREW-APPS-KEEP-UNDO-SEARCH -- 2026-12-28

Three Crew apps bugs in `CortexOS/crew/apps.py`:
- `keep()` checks the stored file's hash, not only its length, so re-dropping a good copy repairs damaged bytes.
- Undo of a dropped page keeps the name set in Netie; it no longer restores the old draft title.
- Listing search matches Unicode case (a title like `ÜBERSICHT` is found). SQLite `lower()` only folds ASCII A-Z.

Does not touch `llm.py`, `openvault.py`, or `freeroute.py`.

## CREW-WHEN-THREE-BUGS -- 2026-12-28

Crew automations: form answers and bookings that arrive while a rule is
stopped are done when it goes back on (look from the cursor, not `on_at`).
A yes/no whose cell cannot be written is noted and said so, not reported
as saved. Each step gets its own retries. `tests/test_crew_when.py`.

## CREW-RUNTIME-THREE-BUGS -- 2026-12-28

Three user-facing Crew run bugs in `CortexOS/crew/runtime.py`:
- wait_for_replies / ask_agent / web_fetch parse integers from words
  (`"60 seconds"`) instead of crashing the run with no answer
- a teammate that reports during the grace window is no longer labelled
  cut off
- a restart that gives up on a run parks leftover active teammates

Tests: `test_a_wait_time_in_words_does_not_lose_the_answer`,
`test_a_teammate_that_reported_is_not_called_cut_off`,
`test_a_run_that_is_given_up_leaves_nobody_working`.

## CREW-LINKS-NAME-MATCH -- 2026-12-28

"What links here" looks at every place a name stands in a text, so a shorter
name after a longer one is still a backlink. Combining vowel signs (Unicode
Mn/Mc) count as part of a word, so Hindi, Tamil and Thai names match.

Tests: `test_a_name_that_stands_after_a_longer_name_still_links_back`,
`test_a_name_with_vowel_signs_is_found_in_a_text`.

## CREW-PDF-PAGE-TOTAL-CONTINUE -- 2026-12-28

A `"Page total"` footer no longer closes a multi-page PDF table. Page 2
stays in the same table, so a printed grand total is checked against every
row, not the last page alone. Page totals still verify against that page's
rows. `test_page_totals_do_not_split_the_table_or_blame_the_grand_total`.
b0107.

## CREW-DECK-REORDER-ADVICE-B0110 -- 2026-12-28

Fixed-rule deck advice for `low_stock` now uses the same at-or-below
reorder-level check as the stock slide. It no longer names the first raw
row when that item is still above its level.

Tests: `tests/test_crew_outputs.py::test_reorder_step_names_an_item_that_is_really_low`.

## CREW-ONBOARDING-TOUR -- 2026-12-27

Crew `/app` shows a first-time **interactive walkthrough preview** of the
three stages (Chat & Helpers, Jobs & Runs, Approvals & Audit Trail). It is
not a live feed and invents no counts or statuses. Skip, close, or Escape
dismisses it and writes `localStorage`; How Crew works (and Find) replays
it. Show me around then walks the real controls with a spotlight: Chat,
an agent, Jobs, a job, Next/approvals, Activity, and the replay control.
Next / Back / Skip / Done. Arrows move the tour; Enter on a focused
button (Skip, Back) activates that button, not Next. Escape during the
tour stores `skipped`. How Crew works is a rail extra on desktop and an
icon-only 44px control in the bar on a phone (no label, so it cannot
cover Review or job steps). Resize across 760px reparents it (1280 to
390 and back). Tour JS is a lazy part so first-load gzip stays under
300 KB. `prefers-reduced-motion` stills the motion.
Playwright covers 1280 and 390. Does not touch inbox / WhatsApp files
(#623).

## CREW-OIDC-GUEST-DEMO -- 2026-12-27

Crew sign-in keeps email/password + TOTP. Google, Microsoft Entra and Okta
OIDC can be added beside it (PKCE S256, state, nonce, CREW_HOSTS redirect
URI including `*.trycloudflare.com`, HttpOnly cookies). Only configured
providers render on `/signin`; secrets stay out of `/me`. Guest demo is
opt-in (`CREW_GUEST_DEMO_ENABLED=1`, off by default): each click mints a
short-lived unique viewer pinned to an isolated `guest-demo` folder, with
the guest flag stored in `signin.db` so a restart cannot leak the cookie
into a live company. Billing, vault, people, names, tables/people, when, keys,
out-everywhere and a live company switch return 403/409. A guest
session never receives live sign-in names, even if Money is turned on. Flag off, the endpoint is 404
and the button stays hidden. OIDC never mints an owner, never auto-creates
an unknown email unless `CREW_OIDC_AUTO_PROVISION=1`, never accepts an
unverified email, and never skips TOTP.

Tests: `tests/test_crew_sso_oidc.py`, `tests/test_crew_guest_demo.py`,
`tests/test_crew_hosts.py`, `tests/test_crew_signin.py` (route gate),
`tests/test_crew_company_app.py`, `tests/test_crew_billing_isolation.py`.

## EXPIRED-ITEMS-CLOCK -- 2026-12-12

Bug: `expired_items` (and corpus `ns_expired_list`) lists SKUs with
`expiry_date < CURRENT_DATE`. The demo warehouse has a growing set of past
dates, so by 2026-12 the canonical answer is past 1000 rows
(`sql_guardrail.MAX_LIMIT`). CI scored a 1000-row page against 1016+ gold
rows as wrong (`test_core_tier_all_correct`,
`test_corpus_confidently_wrong_zero`). Dependabot PRs #558-#561 showed it
on main. Scoring that truncated page as correct is not acceptable
(founder ruling 20:08 SGT).

Fix: keep the warehouse CURRENT_DATE pin (`pinned_date`). Listings compute
the complete set (`compute_sql`, no injected LIMIT). The full rows are
materialized to CSV/Parquet under `data/engine/results/` with
`total_count`. The answer references the complete set. Chat UI previews
the first 1000 and downloads the full CSV. The scorer compares the full
set to gold. MAX_LIMIT stays a display/preview cap only. A caller LIMIT
(e.g. LIMIT 5) is still the complete answer for that question. A listing
above COMPUTE_CEILING (10000) asks back; it is never truncated and scored.
Result artifacts under `data/engine/results/` keep the newest 32 files.
Gates run today and with CURRENT_DATE forced to 2027-06-01.

Tests: `tests/dms/test_accuracy_benchmark.py`, `tests/dms/test_corpus_seeds.py`,
`tests/dms/test_warehouse_clock.py`, `tests/dms/test_complete_listing.py`.

## CREW-RUN-WAVES -- 2026-12-12

Crew Manager now executes planned waves (`CortexOS/crew/harness.py`): a
concurrency cap, a real per-wave barrier, one merged answer. `dispatch.plan()`
stays Cap-2 and still does not run anything; `plan_for_run` uses the 8-seat
ceiling so 10 tasks at limit 4 run in 3 waves. `web_fetch` and `run_tests` are
gated tools (CONFIRM until standing/session grant, runtime denies otherwise),
off by default like MCP/shell. Model calls stay on the existing Crew client.
Expired listings use the full-result fix above (PR #563), not a pinned
under-cap date. Echo-abstain tests no longer substring-match the digits 500
(vq_ hex ids can contain them).

## INSIGHTS-NO-SELECT-01 -- 2026-12-02 (dms#647 AI-FLOOR-01)

Bug: in the DMS armed run on cortexgrade (dms e0d9df22, cloud hops), hr08 and
rt04 came back from `/v1/insights` with `climb.final FORCE_AUDIT_END` and
"no SELECT or WITH query in model output", although the model answered. On
unfenced output, `sql_extract._unfenced` tried keyword starts in text order and
stopped after `_MAX_STARTS` (20). A reasoning preamble that says "with" or
"select" 20 times used the whole bound, so the SQL after it was never parsed.
Fix: upper-case keywords and keywords that open a line are tried first, then
the rest, under the same bound. A query earlier in the text that this order
skips still refuses as a second statement. When nothing is found, the reason
appends the output's shape in sizes only (characters, fence marks, keyword
counts), never its text. That the two live replies had this shape is a claim
until the next armed run shows the shape note. Two other holes are left as
found: SQL longer than 60 lines followed by prose ("no FROM"), and a
```` ```sqlite ```` fence ("fenced SQL does not parse"). Tests:
`tests/dms/test_insights_no_select_01.py`, including a `/v1/insights` route
case that returns the SQL intact and runs it; 5 of its 6 fail on main.

## CREW-AGENT-REGISTRY -- 2026-12-02

Declarative Crew agent registry (`CortexOS/crew/registry/`): one YAML record per capability template and per INSIGHT-AGENTS-01 role (planner, claim checker, verifier, writer). OpenVault is a role name only. Read-only routes `GET /crew/registry/agents`, `/crew/registry/agents/{id}`, `/crew/registry/graph` sit behind `CREW_AGENT_REGISTRY=1`. Flag off, those paths 404 like any unknown Crew path. Offline provider/MCP emulators dry-run a workflow including a spawn. No DMS ask-path change.

## PLAN-SQL-CACHE-LAYOUT-NL67 -- 2026-12-02

SQL-path prompts (plan, first reading, second reading, reconfirm) share one catalog system block (`schema_block` + `values_block`) marked `cache_control: {type: ephemeral}`, then the stage instruction, then the user turn with the question, plan and failures. First and second reading hashes still differ because the stage block differs. Sampled-value probes use `SELECT DISTINCT ... ORDER BY 1 LIMIT n`. `schema_block` lists tables by name; column order stays listed/ordinal. `plan_catalog.narrow` is still grant intersect schema_context once per ask, not the full grant catalog.

## SERVING-IMAGE-01 -- 2026-12-02

Release tags install `[full,dev]` from the frozen `uv.lock`. The `v2.5.0`
tag run died in the unpinned `[full]` install, before any image step.
Main publishes `ghcr.io/netie-ai/cortex` (tags `main` and the full SHA)
after the CI test jobs pass. The process uid is 1200. HEALTHCHECK is
`GET /health` (Constructor keeps `/cortex/login`). Postgres in the RLS
job and `CortexOS/docker-compose.yml` is 18.

## Catalog signature spelling -- 2026-12-02

A base64url signature is accepted only in the canonical spelling. Changing the last character of `space_catalog_sig` can leave the decoded bytes the same, because that character has unused bits. That string is refused, so `catalog_trusted` does not stay true.

## SCALE-08 submit -- 2026-12-02

Off unless `CORTEX_SCALE_SUBMIT` is `1`. On, submit streams the page, caches the semantic layer by sha256 of the file bytes (each load returns a copy), and appends the SQLite ledger under WAL with the schema inited once.

## SPACE-CATALOG-UNBOUND-01 -- 2026-12-02

A Space catalog that does not bind now says why. `space_catalog.unbound_reason(verified)` returns `space_catalog_unbound:<why>`:
- `flag_off`: a catalog was sent, and neither switch is `1`;
- `no_catalog`: the switch is on, and the signed manifest carries none;
- `no_issuer_key`: the verifier resolved no issuer key;
- `space_catalog_signature_missing` or `space_catalog_signature_invalid`.

`open_space_catalog` logs that reason at WARNING once per (space, reason). Binding is unchanged: the same catalogs bind, and the same ones fall back to the demo layer.

Why: in A2's FDE arm (c), hr09 on a Space ask got the demo keyword metric `expired_last_month`. That planner runs only when no catalog is bound, and the journal held no signature refusal. Three of the four causes were silent, so the cause could not be named (F-TBD-94).

Tests: `tests/dms/test_space_catalog_unbound_01.py`, 8 tests:
- each cause's reason and log line;
- a verified catalog binds and logs nothing;
- the flag-off demo path names nothing;
- a cause is logged once per Space.

## FDE-CORTEX-SPACE-CATALOG-01 -- 2026-11-28

Off unless `CORTEX_SPACE_CATALOG` or `DMS_SPACE_CATALOG` is on. On, the metric
chooser and the SQL gate read the asking Space's `Manifest.space_catalog`
(objects, links, measures, definitions, granted tables). No catalog keeps
the demo catalog, which is how the demo Space is sent. A Space with no
approved measures returns `route: generative` and
`Answer.space_catalog_handoff: generative` instead of a reconfirm. Reasons
stay inside that Space's names. Contract 1.12.0, additive. The catalog
is authenticated by `space_catalog_sig` (Ed25519 over
`canonical_space_catalog_bytes`, same issuer key as the manifest).
`canonical_manifest_bytes` drops `space_catalog` and `space_catalog_sig`
with `signature`, so a 1.11 signature still verifies. A missing or invalid
catalog signature is ignored and the ask uses the demo path. A verified
catalog is still intersected with the signed row_predicates. Gate tables
and columns come from that grant and the warehouse schema. A reason names
the catalog's objects and measures, or the code outside_catalog. Flag off,
a manifest that carries a catalog answers the same as one that does not.

## CORTEX-FREEROUTE-ROLE -- 2026-11-27

Off unless `CORTEX_FREEROUTE_ROLE` is `1`, `true`, or `yes`. On, the chat
body sends OpenVault `role` from the call's task (or an explicit `role=`):
sql, reason, summarize, tool, grain, ontology. A body that carries `role`
omits `strict`. Flag off, the chat body bytes are unchanged.

## CORTEX-FREEROUTE-LOCK-01 -- 2026-11-27

FreeRoute copies Retry-After from the response or HTTPError of a per-call
opener. That opener is not installed as ``urllib.request.build_opener``.
Concurrent `complete()` calls overlap. Chat request body bytes are unchanged.

## SCHED-01 cron, zone, retry -- 2026-11-27

Off unless `CORTEX_ROUTINES_CRON=1`. On, a routine accepts a five-field cron
and an IANA zone (Asia/Singapore, and a DST zone such as America/New_York),
the poll is 1 second, a failed run retries with exponential backoff before
the existing error-streak governor pauses, and each attempt is a run-history
row. A fire older than 60 seconds is either caught up once or skipped, per
`on_missed`. Those controls travel in `vars` so the frozen contract schema
is unchanged. Flag off, interval/daily/weekly and the 15 second poll stay
as they were. Run history still keeps 50 rows and redacts key shapes.
Tracks https://github.com/jian-hong/AirGPT/issues/98

## CORTEX_CALL_DEADLINE -- 2026-11-26

Off unless `CORTEX_CALL_DEADLINE` is `1`, `true`, or `yes`. On, `POST /v1/insights`
and crew FreeRoute calls (`POST /crew/insights`, `POST /crew/freeroute`,
`POST /crew/spaces/{id}/messages`) read `X-Deadline-Ms` and pass
min(remaining, the caller's timeout) into OpenVault FreeRoute `complete()`
instead of the 180s crew default. A client disconnect closes the in-flight
httpx call. `/health/features` then reports `call_deadline.tasks` and
`call_deadline.abandoned`. Improve, brain, and suggest calls stay on the
`crew-think` pick and are counted as `crew-think-improve`, `crew-brain`, and
`crew-suggest`. Flag off: the chat body, the timeout, and `/health/features`
are unchanged.

## VERIFIED-QUERY (#321, refs #309) -- 2026-10-30

Contract 1.11.0: `Answer.verified_query_ids` (optional, omitted when empty, so
flag-off bodies keep the 1.10.0 field set; 1.10 clients ignore it). Off unless `CORTEX_VERIFIED_QUERY`
is set. When on, the answer engine's generator is offered steward-confirmed
example queries over tables the session grant names, and lists the examples
it was shown, best first, in `verified_query_ids`. An example is never served
for a different question: a served SQL that copies an example, or matches an
example's result at any row window it spells (derived tables, CTEs, QUALIFY,
offsets, ties included), abstains with `VQ_EXAMPLE_ECHO` unless the question
is the one the steward confirmed and the statement is unchanged. A reused C-MEM
solution or a plan+SQL answer never carries examples. The verified-query
library is kept out of the serve path by new import-linter contracts.

## PICK-READING-01 (contract 1.10.0) -- 2026-10-30

Founder ruling 2026-10-29 (CLAUDE.md section 9, split readings). With
``CORTEX_PLAN_SQL``, ``CORTEX_PLAN_SQL_VOTE`` and the new
``CORTEX_PLAN_SQL_READINGS`` (default off) all on, a vote split's reconfirm
offers up to three of the disagreeing readings in
``reconfirm.readings``: ``{reading_id, statement, row_count, expires_at}``.
The statement is written by Cortex (``CortexOS/plan_sql/describe.py``) from
the gated SQL's syntax tree after every SQL comment is stripped and every
literal is replaced with ``<a value>``; the only literal it shows is the LIMIT
row cap. A model-written name is free text too, so the only names it prints
are the request payload's granted tables and columns, in the payload's
spelling: a computed output is ``computed value N`` (its position), a
reference to a projection alias is shown as what that projection is, a table
alias as its granted table, and a CTE or subquery alias never. Any other name
suppresses the offer. A bare name that is both a granted column and an output's
alias is described as DuckDB binds it: ORDER BY (a whole key) and HAVING (a name
GROUP BY does not list) take the output, so ``SUM(quantity_kg) AS quantity_kg
... HAVING quantity_kg > ...`` reads "having total of quantity_kg"; WHERE,
GROUP BY, the SELECT list and an aggregate's arguments take the column. Two
outputs sharing the name, a HAVING over ROLLUP or a grouping expression,
QUALIFY and DISTINCT ON suppress the offer. Every attribute of every node the
statement reads is stated or suppresses the offer: ``NOT LIKE`` / ``NOT ILIKE``
read "does not match", SEMI and ANTI joins "that have a match in" / "that have
no match in", a single LEFT JOIN "keeping rows of <table> with no match",
``NULLS FIRST`` "with empty values first", EXCEPT and INTERSECT (DISTINCT) the
rows they keep, ``t.*`` "all columns of t"; RIGHT, FULL, ASOF and NATURAL
joins, ``* EXCLUDE``, ``LIMIT n%``, FETCH, ROLLUP, CUBE, GROUPING SETS,
GROUP BY ALL, a schema-qualified or sampled table, ``MAX(x, n)``, an ordinal or
output reference over a star, and EXCEPT/INTERSECT ALL suppress it. A nested
query's output keeps a granted name only when it passes that column on
unrenamed. No value, preview, column list, SQL, rung or model is on
the wire.
Yes and No keep their meaning. ``AskRequest.plan_sql_reading_id`` is the
pick: it re-runs the held reading's SQL through every gate under the current
session grant, with no model call, and every 200 response to a pick echoes
the id in ``Answer.plan_sql_reading_id``. Flags off, or no split, the
response bytes are unchanged.

DMS steps before any customer flag-on (not needed to merge the engine side):

1. Vendor ``contract/openapi-1.10.0.json`` and its ``.sha256``, regenerate the
   client, pin ``cortex-contract>=1.10,<2``, and sort specs by version
   (``1.10`` sorts before ``1.2`` as text).
2. client.py: also drop ``plan_sql_reading_id`` when it is None.
3. ``apply_reconfirm``: copy readings into the reconfirm block as
   ``{index, statement, row_count}`` only. Keep ``reading_id``, the question,
   payload, schema_context and session on the server-side pending entry, never
   in the browser.
4. ``ConfirmBody.reading: int | None`` (1-3).
5. ``/ask/confirm`` and ``confirm_reconfirm``: re-ask with the same question,
   payload, schema_context, session and Space plus ``plan_sql_reading_id``,
   and no ``plan_sql_confirm``. On every 200, a missing echo or a different id
   is engine skew: do not show the answer. With the echo, a served answer is
   the pick; a reconfirm or abstain carrying the echo is shown as a fresh
   reconfirm or abstain, never as the pick. A 409
   ``plan_sql_reading_unbound`` or ``plan_sql_reading_unavailable`` says the
   reading expired and offers a new ask with its own badge.
6. "None of these" is the existing No path (``decline_envelope`` plus
   ``record_decline``).
7. Badge: a served answer carrying the echo maps to ``L2_ANOMALOUS`` with the
   label "you chose this reading; not confirmed by a second reading", never
   ``L2_VALIDATED``.
8. DMS CI gates on ``POST /v1/chat/ask`` and ``/v1/chat/ask/confirm`` with
   ``assert_envelope_valid``, including Cortex test 1b's CASE-label split: the
   offer envelope is abstained with empty values, sources and token, each
   block item is exactly ``{index, statement, row_count}``, and no reading's
   result value appears anywhere; a pick's values equal the Cortex rows under
   ``L2_ANOMALOUS`` with ``audit_id`` and ``drillthrough_token``.

## METRIC-RECONFIRM-QUALITY -- 2026-10-30

Follows #424. The governed-metric reconfirm's closest question is asked back
through the same choose and check before it is offered, so Yes runs a question
that is served. A suggestion that is not served, or that shows a metric id, is
replaced by the fixed text "No question close to this one can be confirmed as
answerable."; Yes on it answers "not found in the database". The chooser now
returns a plain-language `why`, and reconfirm text no longer shows metric ids
or slot names. No on the metric reconfirm logs the same F1 pipeline-failure
ticket as the plan+SQL path (question SHA-256 and length only). The legacy
bridge's document miss falls through to the ladder instead of a blank
envelope. `answer_engine.py` unchanged. No armed run on this branch.

## GEN-GRANTED-CATALOG-01 (#386) -- 2026-10-17

Contract 1.9.0 (renumbered from 1.7.0 by the founder's 2026-10-18 ruling:
main's 1.7.0 is #417's ``Badge.document`` and #321 takes 1.8.0; the frozen
specs through 1.7.0 are unchanged): ``AskRequest`` gains optional
``schema_context``, the same
string and rule as the 1.6 field on ``POST /v1/insights``. On the plan+SQL
path the SQL prompt is the signed grant intersected with the tables, columns
and joins that string declares; a table outside the grant is dropped.
``CortexOS.insights.schema_context`` is the only parser (#404's, which reads
the DMS render), so a DMS table head with ``description=`` text is a table,
not a column of the table above it. The ask route refuses a value by that
module's ``problem`` and ``problem_status``: 422 with the code before any
model call, and ``schema_context_empty`` (no table) is a named 200 abstain,
as on insights; ``schema_context_ungranted`` (no granted table) is a named
refusal. An unknown-column retry adds a did-you-mean name only when a
granted catalog column is a typo of the unknown one (one edit, ratio 0.8);
a column that is not close is never offered and there is no fallback, so an
absent measure gets no hint. An executor error is scanned only after
``redact_db_error`` and its text is not fed back. ``AskPayloadColumn`` gains
optional ``masked`` (Security ruling): only a column marked ``masked: false``
is sampled into the prompt; masked or absent keeps the name and type and
never the values, for 1.7 and older clients too. A schema type token reaches the
prompt only from a fixed list of SQL type words. Each attempt is one
FreeRoute ``complete``; the planner call is folded into it, so
``model_calls`` counts one call per rung attempt. Not a CI claim. 52 effect
not measured.

Round 4 (Lead data-policy ruling, Security NO 5559955242): ``schema_context``
on the ask and value sampling sit behind ``CORTEX_GRANTED_CATALOG``, default
off and separate from ``CORTEX_PLAN_SQL``, until dms#456. Off, the ask reads
the field only for its declared type and answers as without it; no value is
probed. On, a sampled column gives at most 8 distinct values, each stripped
of control and bidi characters, cut to 64 characters and written as a quoted
SQL string literal; the block fits inside the 8192-byte schema cap with the
string; an ungranted table is never probed; only the stock OpenVault
FreeRoute generator is handed values; steps carry counts and sizes only. A
did-you-mean hint is not offered when the edit changes a digit or falls in a
``_``-separated token shorter than 4 characters (``quantity_g`` gets no
``quantity_kg``), and DuckDB's qualified ``Candidate bindings: :`` list is
dropped from retry text.

Round 5 (review of bb9ada4): the contract line is 1.9.0 (``openapi-1.9.0.json``
regenerated; compat 1.7 is supported, 1.9 current, and 1.7 -> 1.9 is checked
additive because 1.8 is not on main yet). compat 1.9 states the one wire
change for older clients: a ``schema_context`` that is not a string, or is
over 8192 characters, is now a request-validation 422 whatever the switches,
where through 1.7 the unknown key was ignored. Did-you-mean words also split
at a lower-to-upper case change and at any non-alphanumeric character, and a
case change in either spelling counts for both: ``TempC`` gets no ``TempF``,
``WeightG`` and ``weightg`` no ``WeightKg``, ``qty-g`` no ``qty-kg``; a typo
inside a longer word (``CustomerNmae``) is still named.

Round 6 (Lead option (a), after #421/#422 merged): the fold stays, and with
``CORTEX_PLAN_SQL_VOTE=1`` the vote's second reading gets its own framing
(``payload.SECOND_READING``: its own system prompt, and the question before
the granted catalog), built only from the catalog, sampled values and the
question. #422's rule "a first SQL written without a plan has no second
reading" would have switched the vote off under the fold, so it is replaced
by a prompt-hash rule: the second reading runs because its prompt differs.
A write whose prompt would hash (sha256 of the exact messages, canonical
JSON) to one the first reading sent, or that cannot be shown to differ, is
skipped (``no second reading: ...``) and only the stronger route can agree;
a sent prompt that matches is not counted. The vote line names both 12-char
hash prefixes. #422's identical-SQL agreement and the second reading's
error-fed retry are kept. Each folded vote ask makes one call fewer
(``model_calls`` ``plan`` counts the first SQL and the second reading). Not
a CI claim; the vote's BIRD numbers were measured before the fold and are not
re-measured here.

## LOW-STOCK-GOLDEN-01 (#434) -- 2026-10-28

A LIMIT that drops rows now orders by each outer table's `row_key`
(inventory is the lot key `sku, location_id, storage_bin`; `sku` alone
repeats). DuckDB does not stable-sort, so `ORDER BY quantity_kg LIMIT 1000`
kept a different 1000 of the 1218 low-stock lots on 1.5.6 and on 2.0.0.
The lot key is unique (0 duplicate lots). The served page is the first
1000 of `quantity_kg, sku, location_id, storage_bin`. The cut is SKU-00423
in, SKU-00471 out, both at 20 kg, on both engines. The joined `locations`
key is appended after the lot key and does not move that cut. The four
low-stock golden answers are re-recorded to that page. A result that
already fits in its LIMIT is unchanged. The count runs only after every
refusal, on the fetch itself: a statement the ladder will not serve is
not counted. `answer_engine` and `l2_generation` stay seat-locked; their
existing `execute_sql` is that fetch, and the gate reports the tied SQL.
The `<2` pin is gone. The must-fail is
`test_low_stock_must_fail_if_clock_or_tie_drift_returns`.

## CX-STRICT-01 -- 2026-10-28

`CORTEX_OV_STRICT` defaults off. Off, every FreeRoute chat body is the same
bytes as before. On, each completion sends JSON `strict: true` (OpenVault #81,
also accepted as header `X-OpenVault-Strict`). A `pin_unavailable` or HTTP 429
raises `FreeRouteStrictError` with `retry_after_s` and the `/ask` path records
`model_requested` and `model_served` on the served step instead of walking
another model.

## METRIC-MATCH-AI-01 (#412, folds #425) -- 2026-10-19

The keyword cascade and synonym equality no longer decide what is served.
An OpenVault step reads the question plus the metric definitions and returns
one declared metric and its filters, or none. It is told that negation and
complements are not the positive metric. A second model call checks that the
chosen metric means the question. Disagreement or uncertainty does not serve:
the question reconfirms (closest question, Yes runs it, No is "not found in
the database") or, when `DMS_L2_ENABLED` is on, goes to the AI SQL path.
Unarmed OpenVault fails closed. No word list and no synonym-equality gate sit
in that decision. `metrics.yaml` is unchanged from main, so no eval question
is copied in as a synonym. "How many shipments are not delayed?" is not
`delayed_count` 1031 (the warehouse has 10969 that are not delayed). The
suite's declared-wording double is not the customer path. `POST /dms/query`
does not search for delayed or late and then run the pre-Q2 ranked listing:
that path served "Exclude delayed shipments and tell me how many remain" as
100 delayed rows after the engine had already abstained. A noun the
ontology does not define (`remain`, `outbound`, `forklift`) is no longer a
regex that refuses before the model: the choose step is told which subjects
exist, and a subject that is not among them reconfirms or abstains because
the model said so. An empty value
dictionary scanned before the lake exists is not cached, so certified
questions with string literals (warehouse WH-A, outbound, CHEMICALS, PENDING)
still serve once the lake is loaded.

## STALE-LAKE-JOIN-FORMS-01 (#410) -- 2026-10-18

A query that reads a table with a declared value domain is checked for every
declared column of that table, not only for an `exp.Column` of that name.
`USING`, `NATURAL JOIN`, `COLUMNS(...)`, a subscript and a column list on a
table alias abstain on a stale lake (`lake_value_domain_stale:<table>.<column>`)
instead of returning 0.0. Parse or scope failure fails closed. The drift scan
still reads the whole table and ignores row predicates; that is now written
in the docstring and `docs/CORTEX_API.md`. `execute_sql` attempts
`SET statement_timeout` before EXPLAIN and that scan; on DuckDB 2.x the SET is a
no-op (no such setting, the error is swallowed), so neither is bounded by it. `DMS_L2_ENABLED` and
`CORTEX_PLAN_SQL` stay off. No contract change.

## PLAN-SQL-VOTE-01 -- 2026-10-18

Off unless `CORTEX_PLAN_SQL_VOTE=1` (with `CORTEX_PLAN_SQL=1`). On the
`/v1/contract/ask` plan+SQL path, a SQL that ran with rows is served only when
a second SQL reading returns the same rows: the same model without the plan,
then the stronger route OpenVault configured. With no two agreeing, DMS gets a
reconfirm envelope (`badge=reconfirm`, `rows=[]`) whose assumptions carry
`PLAN_SQL_VOTE_SPLIT`. A served answer's assumptions carry `step vote-sql`
lines and a `step vote` line saying which readings agreed. `model_calls` keeps its
keys: the same-model reading counts under the rung that ran it, the stronger
route's under `stronger-model`. No contract change. On BIRD Mini-Dev held-out
(n=348) it cut wrong answers 120 to 34 and correct ones 166 to 99. Follow-up: the
same SQL text written with and without the plan now counts as agreement, and the
second reading gets the ladder's error-fed retry; the held-out run keeps 145
correct answers at 77% precision. A first SQL written without a plan has no
second reading. See `docs/subagents_findings/2026-10-18_plan-sql-vote-measured.md`.

## DBOS-3X (#331) -- 2026-10-16

The `agentic`, `agents` and `full` extras take `dbos>=3.0.0,<4`. `uv.lock`
and `requirements/image-full.lock.txt` resolve `dbos==3.3.0`, which adds
`croniter` and drops `typer-slim`. dbos 3.0 removed the admin server, so
`dbos_runtime.py` no longer sets `run_admin_server` and
`DBOS_RUN_ADMIN_SERVER` has no effect. `APP_VERSION` stays
`s1-dbos-resume-v1` so `launch()` still recovers PENDING workflows written
under 2.x.

**Upgrade step for any host with a DBOS system database**
(`DBOS_SYSTEM_DATABASE_URL`, or the default `data/dbos_agents.sqlite`): stop
every dbos 2.x process that uses that database before starting a 3.x one. A
3.x process migrates the system database in place on launch; 3.x reads 2.x
workflows, but a 2.x process cannot read the migrated database. Do not run
2.x and 3.x workers against the same system database, and do not roll back
to 2.x against a database a 3.x process has opened. Draft only. Not a CI
claim. Not PASS.

## CERT-ORACLE-SPLIT (#345, Refs #343) -- 2026-10-15

`cot_climb.gold_sql_for` no longer grades the climb against the L0 serve set
(`packs/dms/semantic/certified_queries.yaml`). `CortexOS/crew/score_oracle.py`
takes serve-set cases out of the climb, held-out, accuracy, paraphrase and
corpus scores and lists each one by name. `bench/oracle/climb_oracle_v1.yaml`
no longer copies the frozen held-out split, and a must-fail asserts climb
oracle ids are disjoint from held-out and the serve set; a climb with no gold
says `NO_GOLD`. `.importlinter` gains `serve-never-reads-oracle`, with
`CortexOS.dms.plan_sql_ask` (the #329 ladder) as a source, and the open()
audit covers the plan_sql path. The climb has no exact-SQL gold until a
development split is written outside held-out, golden and paraphrase files.
Draft only. Not a CI claim. Not PASS.

## IMAGE-AUTH-01 (#363) -- 2026-10-08

`Dockerfile.core` and `Dockerfile.full` no longer set `DMS_AUTH_DISABLED`.
Startup raises `AUTH_DISABLED_WITHOUT_DEV_MODE` and logs that name when the
flag is truthy without `CORTEX_DEV_MODE`. `scripts/check_supply_chain.py`
exits 1 with `AUTH_DISABLED_IN_IMAGE` if a Dockerfile or compose file sets
the flag, and with `DEV_MODE_IN_IMAGE` for `CORTEX_DEV_MODE` on ENV,
environment, and env_file. On a git work tree that scan lists `git ls-files`
only, so an untracked `dev.env` cannot change the verdict. If `.git` exists and `git ls-files` fails, the scan stops with `GIT_LS_FILES_FAILED` and does not walk. `Dockerfile.core` and `Dockerfile.full` set `DMS_REFUSE_DEMO_KEYS=1`. A shipped Dockerfile that omits it, or a tracked compose file or tracked env_file that sets it to anything other than `1`, exits 1 with `DEMO_KEYS_IN_IMAGE`. Auth assertions fail with
`AUTH_TEST_IN_DEV_MODE` when `CORTEX_DEV_MODE` is set. Local auth-off is
`docker-compose.dev.yml` plus gitignored `dev.env`. Draft only. Not a CI
claim. Not PASS.

## BRAIN-FREEROUTE-01 -- 2026-10-08

Cortex #350. `/dms/brain` model steps (`packs/dms/generative/brain.py` `_ai`
and `packs/dms/tasks/suggest.py` `_llm_rank_and_explain`) call
`CortexOS.crew.freeroute.complete`. `import anthropic` and `ANTHROPIC_API_KEY`
are gone from both files. Unarmed or no OpenVault route returns
`model_route_unavailable` with no provider call and no invented model prose.
`suggest(use_llm=True)` keeps the deterministic ranking, stamps `llm_used=false`
and that refusal. `served_provider` / `served_model` are copied from the
FreeRoute stamp. Nothing PASS.

## RUN-AUTH-01 spend gate on model run routes -- 2026-10-08

Cortex #358. `POST /run`, `POST /api/workflows/run`, `POST /api/workflows/resume`,
`POST /api/engine/run`, and (pack dms) `POST /cortex/constructor/run` now depend
on the existing `require_spend` (`require_role("steward")`). Viewer `api_viewer`
is HTTP 403 with the named detail and zero adapter calls. Unknown keys are 401.
A secret mapped to two roles is dropped. A non-rank role string is 403.
`POST /api/engine/run` still uses `get_caller`, so `DMS_AUTH_DISABLED` still
opens that one route as admin, the same as parent. `POST /run` and workflow
run/resume use `require_spend_key` and do not honor the flag. Constructor
`/run` ignores the flag too. `get_caller` does not read the `cortex_api_key`
cookie. Constructor mutations that authenticate only by that cookie require
an exact Origin from `CONSTRUCTOR_ORIGIN_ALLOWLIST` (empty by default; `*`
is a config error). A malformed Origin port is the same named refusal,
`constructor_origin_denied`, not a 500. `POST /api/workflows/cancel`,
`clear`, `recognize`, and `hardware` take a header key only, steward or
above. The session cookie path stays `/cortex`. A steward cookie with no
header is 401 on those four POSTs and the model sentinel stays 0.
A registered-route walk lists every constructor and workflow route, plus
``POST /run`` and engine ``POST /api/engine/run``. A route in that scope
that is not in the table fails the walk. A spend or write route (model
call, run creation, cost write, or store write) still fails on the viewer
dependency.
recognize stays steward and is not in that spend/write set. Workflow GETs
are unchanged. Draft only. Not a merge claim.

## CORTEX-104 C7-05 L2 serve-on-miss -- 2026-10-01

Crew Insights now serves generated SQL on an L0/L1 miss only when
`DMS_L2_ENABLED=1`. The new isolated gate resolves the bound manifest,
uses the existing manifest -> EXPLAIN execution seam, runs plausibility,
and checks output columns and grain against the ontology plan before
stamping `L2_VALIDATED`. Certified SQL must match its stored query.
Gate failures are named abstentions; served provenance copies the model
call's real RouteStamp. The flag remains off by default.
The frozen real-Insights harness has 0 #104-scope wrong answers with the
flag on or off. Real shadow traffic is still absent, so G-sh is not met.
The unchanged L0/L1 Workday misroute predates this branch and is tracked
separately in Cortex #288.
Fifteen checked-in Phase 1b question-shape stand-ins now replay
hand-written same-shape SQL through the real miss path and a minimal
DuckDB fixture. Every head case counts one L2 call and either matches its
oracle multiset or names a gated abstention. Parent `279cbd85` instead
has no Insights L2 call: all 15 copied tests fail on `calls == 1` with
`calls=0`. The unit fixture does not replay or count the external DMS
report's wrong values; route not recorded in the dms#231 trace.

## CORTEX-276 SERVED-PASSTHROUGH — 2026-10-01

Cortex #276. `POST /v1/insights` was calling `stamp_router_fingerprint`
with no RouteStamp, so `router_fingerprint(None)` wrote null/false and
`SERVED_PENDING_272` over the vault stamp already on the envelope.
`run_insights` now records whether `freeroute.complete()` ran
(`model_called`). `stamp_api` passes the RouteStamp of the call whose
SQL was served. Ranking with no model call keeps `served_*` empty and
`served_reason` `no model called`. A model call whose SQL was not the
answer (ranking or abstain served) keeps `served_*` empty and names
that call. Missing vault fields stay null. `served_local` stays true
only for JSON boolean true. `plan_source` is unchanged. `router_fingerprint(None)` still returns
`SERVED_PENDING_272`. `router_fingerprint` and `stamp_router_fingerprint`
already copy a RouteStamp, so this change does not edit `freeroute.py`.
Did not close #276. Not COMPLETE. Off freeze #4/#41-#44.

## CORTEX-272 LOCAL-1 served_* + local hop arming + LOCAL_ONLY — 2026-09-25

Cortex #272 LOCAL-1 (FreeRoute region only). `arming()` may accept an
OpenVault-reported local spendable hop (no process Ollama client).
`RouteStamp` gains `served_provider` / `served_model` / `served_local`
from the OpenVault response only -- never inferred from the requested
model. Missing field is null/false plus a named reason.
`CORTEX_FREEROUTE_LOCAL_ONLY=1` is fail-closed: restriction is sent on
the call; a non-local or unhonoured response drops the answer text and
never falls back to cloud. Insights `served_*` come from the served
RouteStamp (empty stamp stays null/false plus a reason). OpenVault field
mapping is isolated in `freeroute_ov_local.py`. OpenVault#71 merged at
`edead3c4` confirms `local_qwen`, `served_provider`, `served_model`,
`served_local`, `local_only`, `local_reason`, HTTP 503
`openvault_local_only_unavailable` with `error.reason`, and 403
`openvault_vault_sealed`. `served_local` / `local_only` are true only
for JSON boolean `true` (`"true"` / `1` / null / missing fail-closed).
`local_reason` is `""` or one of `local_unreachable` /
`local_model_not_loaded` / `local_base_url_not_loopback`. PENDING
leftovers: `X-OpenVault-Served-*` headers, SSE copies, `tier=local`.
Did not edit the #269/#273 store / `_write_row` / `_stats` / `pick`
region. No direct local model client. No second vault. No LIVE_KEY
rotate. Ceiling: merged, local not proven until a live run shows
`served_local=true` on every call. Refs #272. Off freeze #4/#41-#44.
Rebased onto #273 / OV#71 `edead3c4`.

## CORTEX-269-ROUTER-1 route store + fingerprint — 2026-09-25

Cortex #269 ROUTER-1. Additive route-store columns for provider token
usage and a `split` tag. Shadow, held-out, and benchmark rows do not
train `pick` (`_rows`/`_stats` filter; pick ranking unchanged). Insights
answers carry `served_provider`/`served_model`=null, `served_local`=false
with a #272 reason, plus `learn_enabled`/`learn_source`/`route_store_id`.
Never inferred from the requested model. Baseline script refuses unless
`CORTEX_FREEROUTE_LEARN` is set and `arming()` is armed with
`spendable_hops > 0`; writes the arming reason either way; does not invent
baseline numbers; no live number counts until prove is armed. LEARN
default unchanged. Did not touch arming logic or RouteStamp served_*
(#272). Did not touch #235/#211/#265/#267/#268/#270/#272 or freeze
#4/#41-#44. Did not close #269. No PASS.

## CORTEX-211-NARROW honest plan_source=ontology_plan — 2026-09-25

Cortex #211 NARROW covering swap. Studio generative-ask on Insights now
emits `plan_source=ontology_plan` only when SQL came from NL -> ontology
plan -> FreeRoute SQL -> validate. Non-plan answers (EngineBridge L0/L1
CERTIFIED, unarmed REFUSE, invalid SQL) stamp `other` and never
`ontology_plan`. Request `mode=ontology_plan` is not a stamp. `query_sql`
is set only alongside honest `ontology_plan` so DMS cannot infer from a
relabel. Reuses closed #196 Insights spine + FreeRoute arming. Unarmed
fail-closed. No second vault. No DMS SoT edits. No OV LIVE_KEY rotate.
PASS-honest-INCOMPLETE: no live DMS #231 re-prove (nearness is Studio
ontology_plan > 39/52 WRONG=0). Off freeze #4/#41-#44. Did not close #211.
HTTP `InsightsAskIn` stays the frozen OpenAPI shape (no `query_plan`/`mode`
fields). Extra JSON is ignored; `plan_source` is never copied from `mode`.

## CORTEX-COT-CLIMB covering increment (G1 plan + exact vs gold) — 2026-09-23

Cortex #212 covering increment after leftover honesty. Insights
`generate=true` CoT/route/improve now consumes the G1 `generate_ir` plan
in think/SQL prompts and re-thinks with prior SQL + `route_step`.
`measure_climb` reports this_run gen **and** exact vs frozen DMS #180
(gen 57.69% / exact 38.46% WRONG=0 @ d2f116a6). Exact uses certified
YAML gold when id/expected_sql is present; empty complete stays 0.00%
exact -- not invented 38.46%. Fixture 40.00% gen / 0.00% exact is not
like-with-like. Status INCOMPLETE; #212 stays OPEN. Unarmed fail-closed
REFUSE. Reuses gen_cfsm G1 + dag_runner. JEPA proxy. Off freeze
#4/#41-#44. Local focused tests only. Not a GitHub CI claim. Not COMPLETE.

## CREW-8020-FACTS facts.md HUD + fail-closed live :8020 prove — 2026-09-23

Cortex #232 leftover from closed EPIC-CREW #116 + merged PR #210 @
c0385603. Memory list/save/search/export markdown via `facts.md` still
survives Clear chat. AppShell Memory nav now scrolls to `#memoryPanel`
and paints facts.md + body (R-0001). `GET /crew/facts-prove` is the
display law; `GET /crew/facts-prove/live` / `python -m CortexOS.crew.facts_prove`
GET-probes live `:8020` after founder restart. Host-down is `NOT_PROVEN`.
Does not start or kill `:8020` (R-0015). Does not invent CI live-host
green, RELEASE, product COMPLETE, CoT/#212 COMPLETE, or trained JEPA.
Off freeze #4/#41-#44. Did not seat #197-#200. Buyer Control+Crew may
still be FAR.

## CORTEX-COT-CLIMB leftover honesty gap — 2026-09-21

Cortex #212 leftover. CoT/route/improve on Insights `generate=true`
consumes think in the SQL prompt and re-thinks on improve. Harness
`POST /crew/prompt-harness` still measures via `cot_climb.measure_climb`.
Like-with-like is the pinned 26 ids from DMS #180 @ d2f116a6 -- not the
5-item fixture, not a label-only n==26. Fixture 40.00% (2/5 WRONG=0) vs
frozen gen 57.69% / exact 38.46% WRONG=0 -- baseline not replaced.
Pinned-26 empty complete measures 0.00%; does not invent a better %.
Status INCOMPLETE; #212 stays OPEN. Unarmed fail-closed. Reuses gen_cfsm
G1 + dag_runner. JEPA proxy. Off freeze #4/#41-#44. Local focused tests
only. Not a GitHub CI claim. Not COMPLETE.

## EPIC-PROMPT-HARNESS-CLIMB measure vs #180 on FreeRoute free/normal — 2026-09-18

Cortex #227. Prompt+harness climb loop on tip CoT/FreeRoute/distill
surfaces (no parallel stack). `GET /crew/prompt-harness` stamps the law;
`POST /crew/prompt-harness` measures via `cot_climb.measure_climb`.
FreeRoute free/normal only; unarmed fail-closed. Distill (D) is
ideas-only (`run_distill`); GPU finetune / trained JEPA / LangGraph paste
/ invent-COMPLETE REFUSE. Fixture coverage 40.00% (2/5 WRONG=0) vs frozen
DMS #180 gen 57.69% / exact 38.46% WRONG=0 @ d2f116a6 -- baseline not
replaced; like-with-like false. #212 stays OPEN/INCOMPLETE. Off freeze
#4/#41-#44. Local focused tests only. Not a GitHub CI claim. Did not
invent live `:5000`/`:8020` green. Not COMPLETE.

## LIBERTY-PREDICT-GOAL plan language + proxy V(s,a,g) — 2026-09-18

Cortex #225. Extends #223 liberty seek and #224 proxy collapse: operator
set/predict-goal on Control+Crew is plan language plus tabular/proxy
G2.2 `action_value` V(s,a,g). `POST /crew/liberty/predict-goal` returns
PLAN with `plan.language=plan` and `values[]` (s, a, g, value). Trained
forecast / future-observation requests REFUSE. JEPA absent/proxy-only
still fail-closed honestly -- no invent trained forecasts. Tool
`cortex_liberty_predict_goal`. Control GET-displays. CoT climb #212
stays INCOMPLETE; DMS #180 gen 57.69% / exact 38.46% WRONG=0 cited, not
replaced. #224 is proxy collapse only. Off freeze #4/#41-#44. Local
focused tests only. Not a GitHub CI claim. Did not invent live
`:5000`/`:8020` green. Not COMPLETE.

## LIBERTY-JEPA-COLLAPSE proxy collapse_score on buyer liberty path — 2026-09-18

Cortex #224. Extends #223 liberty seek: when the Control+Crew buyer path
collapses candidates it uses G1 `CortexOS.execution.gen_cfsm.collapse_score`
(proxy cosine on the scoreboard embedding). `jepa` stamps stay
proxy / not-trained / not world-model / not COMPLETE -- invent-trained
claims are refused. Collapse miss labels `collapse.ok=false` and leaves
scores empty rather than inventing a trained WM. CoT climb #212 stays
INCOMPLETE; DMS #180 gen 57.69% / exact 38.46% WRONG=0 cited, not
replaced. Predict-goal is #225. Off freeze #4/#41-#44. Local focused
tests only. Not a GitHub CI claim. Did not invent live `:5000`/`:8020`
green. Not COMPLETE.

## LIBERTY-SEEK G2.1 seeker on Control+Crew — 2026-09-18

Cortex #223. Surfaces the existing G2.1 seeker (`CortexOS.execution.seeker`)
on the Control+Crew buyer API/UI. `GET /crew/liberty` is the Control
GET-display map (F-0030, spawn=false). `POST /crew/liberty/seek` starts
governed proactive seek with an F1 `engine.seek` audit trail. No bound
goal REFUSE. `execute=true` PARK (`executed=[]`) -- no invent autonomy.
Tool `cortex_liberty_seek` is propose-only. JEPA remains the cosine /
action_value prior; trained WM is #224, predict-goal is #225. CoT climb
#212 stays INCOMPLETE; DMS #180 gen 57.69% / exact 38.46% WRONG=0 cited,
not replaced. Off freeze #4/#41-#44. Local focused tests only. Not a
GitHub CI claim. Did not invent live `:5000`/`:8020` green. Not COMPLETE.

## CORTEX-API-SURFACE stable Insights API — 2026-09-17

Cortex #213. Engine `GET|POST /v1/insights` is the stable consumer path
for NL then ontology then SQL then validate / Insights envelopes
(CERTIFIED|ABSTAIN|REFUSE). Reuses `run_insights` + FreeRoute + cot_climb;
Crew `/crew/insights` stays a chrome alias. AirGPT `POST /dms/sidecar/insights`
is the same path (no parallel invent stack). Callers do not hold provider
keys; `GET /v1/insights/keys` reports local vs cloud hops without secrets.
A-0009: armed generate from a non-loopback peer needs the caller's own
`ov_` key. `cortex-contract` 1.2.0 unchanged (sibling surface, not a
minor). CoT INCOMPLETE; DMS #180 gen 57.69% / exact 38.46% WRONG=0 cited,
not replaced. G4 litellm/brain/suggest not expanded (P24.1). Off freeze
#4/#41-#44. Local focused tests only. Not a GitHub CI claim. Did not
invent live `:5000`/`:8020` green. Regenerated `contract/openapi-1.2.0.json`
(+ sha256) after InsightsAskIn appeared in FastAPI `components.schemas`;
allowlisted `/v1/contract/*` operationIds unchanged; no contract bump.

## CORTEX-COT-CLIMB consume FreeRoute think-path — 2026-09-17

Cortex #212. Insights `generate=true` runs CoT/route/improve through
`CortexOS.crew.cot_climb` (think then SQL then `gen_cfsm.route_step` then
improve). Consumes the #215 FreeRoute adapter (`complete`, `validate_sql`);
does not rewrite arming, pick, identity, or `integrations/freeroute.py`.
JEPA stays proxy. Unarmed fail-closed. Validated SQL is ABSTAIN, never
CERTIFIED. Fixture coverage 40.00% (2/5, WRONG=0) vs frozen DMS #180
gen 57.69% / exact 38.46% WRONG=0 @ d2f116a6 -- baseline not replaced.
G4 litellm/brain/suggest not expanded (P24.1). GET `/crew/insights` stamps
`cot_climb` as INCOMPLETE (baseline cited, not replaced). Not #211/#212 COMPLETE.
Off freeze #4/#41-#44. Local focused tests only. Not a GitHub CI claim.

## CORTEX-OV-FREEROUTE follow-up: one FreeRoute layer — 2026-09-18

Cortex #211 reopened on an independent Verify NO at `ceb7fc2`. `CortexOS/
integrations/freeroute.py` becomes the single model layer for the engine, the
DMS pack and Crew: sync and stdlib-only, so `answer()` calls it with no event
loop and Crew adapts it on an executor. Armed is OpenVault's own
`/api/freeroute/status` (reachable, unsealed, pooled keys, a spendable
non-cortex hop) - env keys, a local Ollama and key rows never arm. The
credential is an operator-issued `ov_` key OpenVault verifies, or the loopback
tier; a 401 disarms only the credential sent, and the Cortex key is never lent
to an HTTP caller (A-0009 relay rules on `POST /crew/freeroute` and Insights
generate). The measured route is live hops x OpenVault catalogue, persisted in
sqlite and scored on validator verdicts (SQL gate, plausibility, static
guardrail) against the model OpenVault **served**, because a requested model is
only a preference. Engine generative-ask drops the `gpt-4o-mini` default and
names the OpenVault cause in the customer abstain; a Space document answer now
says why L2 was not used. Crew generate validates with sqlglot plus the engine
guardrail and still returns ABSTAIN with no values. DMS #180 stays cited
cross-system only (offline `bind_plan`, badge-only judge). Local
`pytest tests/test_crew -q` **296 passed**; engine generative-ask set **392
passed**. Live `:5000` was down during this work. Not a GitHub CI claim.

## CORTEX-OV-FREEROUTE central AI layer — 2026-09-13

Cortex #211. OpenVault FreeRoute is the model path for Crew Insights
generative-ask and for `POST /crew/freeroute` (prompt / think / act). Extends
existing `CortexOS/crew/openvault.py` arming; no second vault. Vault-armed
(local or cloud keys) required; unarmed fail-closed. Measured route among
bundled families (DeepSeek+Qwen+...), not a hardcoded grok-only path.
Identity `cortex:crew` (`GET /crew/identity`); keys stay in OV; no mint.
Generated SQL is validated against ontology and not executed in Crew.
L0/L1 `EngineBridge` ask unchanged. DMS #180 Formal GREEN @ d2f116a6
(gen 57.69% vs exact 38.46%, WRONG=0 both) cited as baseline only. Off freeze
#4/#41-#44. Local `pytest tests/test_crew -q` **287 passed**. Not a GitHub CI
claim. Did not implement #212 / #213.

## CREW-INSIGHTS intent to ontology to DMS ask — 2026-09-07

Crew AI-for-database ask spine (Cortex #196). Ontology where+importance is
ranked before any insights ask. Constrained trials reuse `EngineBridge` /
`POST /dms/query` (no free-form SQL in Crew, no EPIC-020 widen). Certified
envelopes carry include/exclude/unsure; missing audit or invented adds
REFUSE. Excel/PPT/Copilot deferred to #197-#199. Cloudflare Computer isolate
is the preferred later export runtime (CREW-RUNTIME); this slice does not
export. Keys stay on the OpenVault-armed Crew engine bridge. 1GB to 10TB is
a design target only, not COMPLETE. `GET/POST /crew/insights`, tool
`cortex_insights`, AppShell Insights plane. Local `pytest tests/test_crew -q`
**275 passed**. Not a GitHub CI claim.

## CORTEX-APPSHELL operator shell around Crew — 2026-09-06

AppShell nav wraps existing Crew chrome. Apps launcher tiles (DMS, Constructor,
AirGPT, OpenVault, Pointer, Space, Control) open via deep-link/iframe/panel and
show GET health when probes are on. Control tab embeds/deep-links `:8040` GET
surfaces with banner Display only F-0030; no converse copy; no POST
run/goal/route/secrets; Control is not Crew spawn. Audit tab deep-links
Constructor RSF Audit/Operate and surfaces honest `rsf_operate` statuses.
Cmd-K registers the new pages. Mobile-ready rail/drawer CSS. Local
`pytest tests/test_crew -q` **261 passed**. Off freeze
#4/#41-#44. Rebased onto main after #194 CREW-ASSIGN, #193 LIFE-HARDEN,
and #192 FACTS-MD. Assign notes, LIFE chips, and FACTS HUD stay.

## CREW-ASSIGN destination router (OpenVault-only) — 2026-09-06

Assign surface on CortexOS/crew (parent Cortex #116). `GET /crew/assign` is
the coordinate map; `POST /crew/assign` is the only execute path. Destinations:
Cortex Crew (live spawn/brief), local model (live when loopback/Ollama armed),
Claude Code / Claude App / Cursor Cloud Agent / AirGPT (preview handoff).
Unarmed destinations refuse. Credentials stay in OpenVault; Crew does not
grow a second vault. HUMAN_STOP for live SSH and cloud-agent spawn. Control
GET `/v1/belt.assign_map` is display-only (POST stays 405). Rebased onto
CREW-LIFE-HARDEN (#193 / a26f517d) and CREW-FACTS-MD (#192). Local
`pytest tests/test_crew -q`: **256 passed**. Not a CI claim. Live `:8020`
needs founder restart.

## CREW-LIFE-HARDEN spawn/wait/stop/idle honesty — 2026-09-06

Life verbs were already on main (spawn/kill/stop, slash wait/idle/goal, goal
survives clear). This slice closes honesty gaps only: parked `waiting` is not
a live/thinking chip and is not "still working" for `wait_for_replies`;
`/idle` forces status idle without dropping mode/goal text; HTTP
`POST .../wait` and `.../idle`; stop parks the HUD immediately then cancels
work; mode toggle no longer wipes `goal_text`. Stop/idle/wait still DENY
Manager and do not touch `:8020`. Rebased onto `afbd4ae1` so facts.md
clear survival from #192 stays. Parent #116. Control untouched. Local
`pytest tests/test_crew -q`: **245 passed**. Not a CI claim.

## CREW-FACTS-MD Memory HUD + facts.md survives clear — 2026-09-06

Follow-on under CLOSED Cortex #116. Memory panel paints `facts.md` + body
from `/crew/spaces/{id}/memory` (list/search/save/export, scopes
space|user|agent|run). Chat clear drops transcript only; `facts_survived`
is on the clear envelope and facts reappear via `renderMemory`. Tests:
`test_clear_does_not_wipe_facts`, `test_export_markdown`. Local
`pytest tests/test_crew -q` **241 passed**. Not a CI claim. Control not
touched.

## CREW-A2A-HARDEN ask cards + deadlock honesty — 2026-09-06

Operator-visible bot-to-bot messaging on existing Switchboard (parent Cortex
#116). Ask/broadcast/wait_for_replies stay fail-closed: wait-graph deadlock is
refused, and wait_for_replies is DENIED when someone is waiting on your answer.
HUD threads carry waiting/dead/timeout counts; pending asks show as cards with
empty hops (no invented replies). Chrome Activity/log use that HUD. Control
not touched. Local `pytest tests/test_crew -q`: **237 passed**. Not a CI claim.

## RSF-07 eval corpus + Audit/Operate trace — 2026-09-06

Frozen RSF cases under `CortexOS/execution/rsf_corpus/` score live `run_rsf`
(happy / abstain / refuse, bake-off surfaces, FreeRoute vs OmniRoute). One
confidently-wrong CERTIFIED fails the suite. `render_audit_operate` feeds
Constructor AUDIT/OPERATE with per-stage status + chosen_option + route_trace
and will not display invented CERTIFIED after a gap. Closes Cortex#156
(parent EPIC-RSF #151). Local pytest only; not GHA. R-0003 verify is a
different run.

## CREW-ROUTER-HARDEN OpenVault/FreeRoute multi-API arming — 2026-09-06

Crew inference sources can be armed from OpenVault without keeping API secrets
in `data/crew/keys.json`. Vault-armed hosts (Groq/Google/OpenRouter/...) show
as configured, route through FreeRoute when the vault is live, and refuse with
a reason when unarmed. `GET /crew/providers` and `/crew/health` stamp `chosen`
(label/model/source/connector). Plugins arm checkboxes call
`POST /crew/connectors/{slug}/arm`. Grok Bot stays OFFLOADED. Local
`pytest tests/test_crew -q` 231 passed. Parent #116. Does not prove live `:8020`.

## RSF-06 distill harness (myn8n/LC/LF/GenCFSM → Netie-native) — 2026-09-06

In-process `run_distill` reads an options-class recipe, studies names-only analog
trees (or in-repo gen_cfsm + G1), and emits Netie-native candidates plus learn
traces. Loop is improve → scale-check → improve. Paste as Constructor engine is
REFUSE. Failed scale-check is INCOMPLETE, not invent-green COMPLETE. Strengthens
import-linter contract 3. Closes Cortex#155 (parent EPIC-RSF #151). Local pytest
only; not GHA.

## CREW-MEMORY-API collection scopes on CortexOS/crew — 2026-09-06

Collection-scoped markdown memory (parent Cortex #116). HUD Save / Search / Export
use `/crew/spaces/{id}/memory` with `scope=space|user|agent|run` instead of
UI-derived capped facts. Space remains `memory/facts.md`. user/agent/run persist
under `spaces/<id>/collections/<scope>/<owner>/` and survive Clear chat. Recall
payloads stay inside the untrusted wrapper. Slash remember/recall/forget still
write only the space collection (no dual-write with standing-policy or CLAIMS).
Control not touched. Local `pytest tests/test_crew -q`: **211 passed**. Not a CI claim.

## CREW-POLICY-STANDING server ladder on CortexOS/crew — 2026-09-06

Standing allowlist / session / one-off from Settings is Crew policy SoT, not
localStorage. `GET|PUT /crew/approvals` and `POST /crew/approvals/revoke` hold
mode + standing + circuit; confirm approve/deny records grants and deny streaks.
`policy.decide` / `decide_with_approvals` skip per-call confirm only when a
session or standing grant covers the tool. Three denies trip the circuit-breaker
(standing revoked). Per-agent grants only tighten the crew floor. Parent #116.
Control untouched. Did not mint a second epic. Local `tests/test_crew` 216 passed.

## RSF-04 orchestrator (research→segment→classify→filter) — 2026-09-06

In-process `run_rsf` emits per-stage RSF-02 wire artifacts (CERTIFIED|ABSTAIN|REFUSE).
A non-CERTIFIED stage blocks later CERTIFIED. Research is fail-closed on OpenVault
leave-machine. Distill options stay advisory; n8n/LangChain/LangFlow cannot be the
chosen product engine. Bake-off hooks exist with null metrics. No `/v1/rsf`.
Closes Cortex#154 (parent EPIC-RSF #151). Local pytest only; not GHA.

## CREW-BELT-CLAIM ticket leases on CortexOS/crew — 2026-09-06

Crew (not Control) is lease SoT. `POST /crew/tickets/{id}/claim` binds worker + TTL;
409 if another worker holds a live lease or Ticket Runner SEATED the spec.
`POST /crew/tickets/{id}/release` succeeds only for the holder (403 else, 409 if
not held). `GET /crew/belt` / `GET /v1/belt` keep the Control display contract and
add `leases` / `lease_owner`. Chrome Claim/Release calls those POSTs; 409/403 toast
with no silent retry. Does not write CLAIMS.json. Local `tests/test_crew` 208 passed.
Does not prove live `:8020` until restart.

## Engine capability: cost ledger + DAG parallel + T0 routing — 2026-08-28

General Cortex engine (not DMS-specific):

- **Cost ledger:** `run_dag` hydrates prior spend from Postgres at run start;
  `records_for_run()` filters in-process records; `GET /api/engine/runs/{run_id}/cost`
  returns total MYR + node records; `POST /run` response includes `total_myr`.
- **DAG runner API:** `parallel`, `max_parallel`, and `resume` exposed on `RunDAGRequest`.
- **T0 routing:** `invoke_routed_completion` short-circuits Tier T0 — zero cost, no adapter call.
- **Ledger all nodes:** `ensure_node_record` after every DAG node; Postgres fetch on GET cost.
- **Memory:** `POST /api/memory/assemble` returns prompt-ready `text_blob` + hits.
- **RAG health:** `/health/features` exposes `rag.dense_available` + `qdrant_configured`.

## CI gate: billing FAIL + python spawn + OpenAPI drift — 2026-08-28

Email CI reds across `main` and open PRs are org Actions billing (jobs never
start; private repo). `app_runner._render_argv` maps bare `python`/`python3`
to `sys.executable`. Regenerated `contract/openapi-1.2.0.json` for additive
`QueryObjectsRequest.session_id` so `export_openapi.py --check` passes.
Local mirror of all required checks PASS including rls-proof on Postgres 16
(1474 pytest). GitHub checks still red until Billing & plans is fixed.

## CONTRACT-01 one module identity — 2026-08-26

`cortex_contract` is one package. Consumers pin it; they do not import `CortexOS`.
Merged as #69.

## DOC-01 stop claiming Wasm sandboxing — 2026-08-26

README / ARCHITECTURE no longer claim an in-process Wasm sandbox the engine
never ran. Merged as #68.

## GitHub PAT still cannot see private Netie-AI — 2026-08-25

Used the operator fine-grained PAT as `jian-hong`. It authenticates and still
404s `Netie-AI/Cortex` and every private product name. GitHub header
`allows_permissionless_access=true`. Cursor All-repos on Helio.AI is a
different org than this Cortex checkout. `estate_status` now prints that
access note. Revoke any PAT pasted in chat.
## P23 agentic-loop PRD (plan, not built) — 2026-08-25

Mapped the Netie estate (Cortex, OpenVault, AirGPT, DMS, Constructor, Crew,
Pointer, Control, KB, OpenIDE, Spaces) and scored the engine against a live
Cursor cloud-agent loop. Verdict: API connect != Cursor-class agency.
PRD: `docs/strategy/AGENTIC_LOOP_CAPABILITY_PRD_2026-08-25.md`. Parking P23.
distill: skill_distill/captures/2026-08-25_cursor_cloud-agent-loop.md
No execution-path change. No LangGraph.

## DMS handoff — F40 / FF-03 / VQ-01 / EPIC-015 / ledger honesty — 2026-08-25

Cortex engine half of the DMS handoff. Did not re-implement DMS envelope mapping.

- **F40:** `_is_abstain_signal` treats `refused` as abstain. `_abstain_refused`
  emits route/layer/badge=`refused`. Contract ask never stamps `Badge.SESSION`
  on a refusal. Manifest refusals use `_abstain_refused`.
- **FF-03:** `SqlGateAbstain.__str__` names `.violations`. `L2Attempt` returns
  them instead of dropping them. Draft Cortex PR #41 left conflicting.
- **VQ-01:** certified queries load `synonyms:`; L0 match is exact on canonical
  or declared synonym; BETA rewrites to SKU-BETA before lookup; certified SQL
  runs `normalize_sql_literals`.
- **EPIC-015:** re-sliced in ARCHITECTURE.md. Retrieve + route-then-doc-RAG are
  shipped; live Qdrant demo is the RAG-01 remainder.
- **ledger.verify:** append read-back via existing `list_entries`. Phantom
  id+hash → 500 `ledger_append_not_on_chain`. Verify fails closed past the tip
  and on seq gaps. No sixth DMS port.

## Crew production ship-gate (Netie-AI estate) — 2026-08-25

Crew capability templates for Security, Reliability, Infra, Architecture,
Observability, and Surface, plus a deterministic `ship_gate` over
github.com/Netie-AI. Surfaces pick domains (RTL skips WCAG; empty AIM fails).
A six-heading sweep collapses to one Gate. Skip is not pass. File presence
is not SOC2/HIPAA/GDPR. Tools: `estate_status`, `ship_gate`. Do not auto-merge.

Also scores private product repos the operator screenshot confirmed
(dms, Netie-KB, Pointer, landing, Space, netie-control, ViKing, RUMA-Houser).
A GitHub 404 from this token is not absence. Grant the GitHub App
All repositories. Do not build a remote-login box. Flags accidental
copies on github.com/jian-hong (Vking duplicate, committed venv, optio fork).

## Auto-merge perfect PRs — 2026-08-22

CI job `auto-merge` squash-merges a non-draft PR when lint-type-test,
base-install, protected-paths, rls-proof, and secrets-scan are all SUCCESS
and the PR is mergeable. Drafts, dirty/behind, and failed checks stay open.
Rule: `.cursor/rules/merge-perfect.mdc`.

## Constructor desk + computer-control probe — 2026-08-22

Operator desk at `GET /api/connectors` (Constructor-style sidebar). Agents
post into the existing dispatch port. Pointer reports the computer-control
probe. UACC / computer-control-mcp / Windows-MCP are catalogued. Default
OFF. Invoke fails closed. This Linux host cannot attach Windows-MCP and does
not `pip install uacc`. MCP tools: `computer_control.status` (read-only),
`computer_control.invoke` (gated). Workspaces add pointer / omi / openvault.
distill: skill_distill/captures/2026-08-22_computer-control-mcp.md

## Workspace + Cursor connectors — 2026-08-22

Cortex is the orchestration layer. Cursor is a worker surface. Normal chat
goes to the chatbot workspace; every new **task** opens a **new** Cursor chat
on cortex / netie / dms / chatbot (env `CORTEX_WS_*`, Windows defaults
`D:\Cortex` `D:\Netie` `D:\DMS` `D:\chatbot`). Retrieve + instruct live on
`CursorSessionPort`. No LangGraph. No sidebar clicks (parked).

HTTP: `GET /api/connectors` (UI), `/workspaces`, `POST /dispatch`,
`/cursor/chats`, `/cursor/chats/{id}/messages`, `/instruct`.
distill: skill_distill/captures/2026-08-22_cursor_orchestration-outside-editor.md

## ANS-01/02/03 answer-path shape — 2026-08-22

Three tickets, one funnel. The router was answering a question adjacent to
the one asked, badged `governed_metric`.

- ANS-01: an exclusion clause that names an exact SKU plus a conjunction
  (`and` / `dan` / Malay `keluarkan`…`dari`) now ends at the entities that
  resolve, so the two stop/skip lists cannot disagree. Applied and answered.
- ANS-02: an aggregate over a ranking (sum/average/total of top N) abstains
  and names the two-step path that works. Discourse lead-in `i mean` is not
  an average.
- ANS-03: a ranking grouped by a known non-SKU dimension abstains rather
  than returning the warehouse-wide `revenue_total` as one row. SKU rankings
  that say "by total revenue" still rank.
- Asserted on rendered text and rows, not SQL. ANS-04 unknown-subject
  abstain is unchanged.

## ANS-04 unknown subject abstain — 2026-08-22

`answer("top 3 customers by amount")` was badged `governed_metric` and rendered
as Top 3 sales over SKU rows. There is no customers table. `_wants_sales_rank`
matched bare `top N` and ignored the unconsumed subject noun. A correct grant
did not make the substitution honest (different from #14/#45 unbound).

- Named subject nouns are checked against the semantic layer's tables/aliases
  before L0/L1/skills. An undefined subject abstains and names the entities
  the layer can answer about.
- Sales rank will not compile when the named subject is not a SKU.
- Bound demo-table questions still answer (R-0005). Unbound still abstains.
- Asserted on rendered text and rows, not SQL.

## Unbound session must abstain — 2026-08-22

A session with no binding was answering from the demo warehouse on
`POST /dms/query` (badge `governed_metric`, `grant_kind local-self-issued`,
all six demo tables granted). The table-intersect never fired because the
self-issued grant already contained every table.

- `route_to_metric` now returns the tables its plan will read (from the metric
  definition, not by re-parsing compiled SQL).
- Served doors (`/dms/query`, `/mcp/call`) fail closed when nothing is bound
  or the grant is self-issued. They do not mint a Space grant.
- Bound demo-table questions still answer (R-0005). A bound abstain names the
  sources the session *can* answer over.
- Rewrote `test_unbound_session_still_answers_and_says_the_grant_is_self_issued`
  to expect abstain. Cortex#36 "total" routing and Cortex#39 (customers -> SKUs)
  are untouched.
- C2: L2 generation no longer imports `packs.dms.generative` from
  `answer_engine`. The engine holds `L2GenerationPort`; `attempt_l2` lives on
  that seam. Pack registers the adapter. No C2 ignore added.
- Sample warehouse now includes `SKU-BETA` in inventory and one IN
  transaction so G4 `BETA` -> `SKU-BETA` can resolve. OUT rankings unchanged.
  PowerShell autostart tests skip when `powershell` is not on PATH.
- Vocabulary maps `kilograms` / `by weight` to the volume rank the router
  already knows, so those paraphrases stop compiling as sales-by-value.

## Router audit — generalization benchmark, routing fixes, hot-path perf — 2026-07-27

**New measurement.** `bench/paraphrase.py` + `bench/golden/dms_paraphrase_v1.yaml`:
85 ordinary paraphrases of the 36 golden intents, scored against the same canonical
SQL. `bench.accuracy` cannot detect brittleness — the L1 router is hand-written
regex, so it passes its own phrasings by construction. Baseline was **23.5%**
robustness; now **64.7%**, with **0 confidently wrong** answers (100% answered
precision) and golden still 36/36.

**Routing fixes (a bad classifier failing in both directions):**
- `destructive_intent()` replaces `\b(drop|delete|…|update|create)\b` over raw
  English. It refused `"update me on the delayed shipments"` and `"cost by
  drop-off point"`, and missed `"wipe all supplier records"`, `"remove the
  inventory table"`, `"erase everything in inventory"`. Now SQL-statement shapes
  + (mutation verb → data object), benign idioms stripped first, copula-preceded
  verbs ignored; refusals carry an auditable cause. Enforcement is unchanged —
  `sql_guardrail`'s sqlglot AST check was always the real gate.
- `RAG_KEYWORDS` fired on the bare openers `what does` / `explain`, so analytics
  questions were answered from the supplier-contract corpus. Now requires a
  document noun.
- Dead branch: `\b(utilis|utiliz|how full|usage)\b` could not match the word
  "utilisation" (trailing `\b` fails before "ation"). Hidden because the golden
  question hits L0 certified. Now `utilis\w*`.
- `packs/dms/semantic/vocabulary.py` (new) — business phrasing → router
  vocabulary in front of L1, the idea already declared as `synonyms:` on every
  metric and read by nothing. **Slots stay on the original question**, so a
  rewrite of the words can never move a number, a threshold or a direction;
  asserted by test.

**Perf — 85% of query latency was overhead, not work.** Single-thread
**1090 ms → 80 ms/query (13.6×)**; 8-thread **3.4 → 38.5 q/s (11.3×)**, p50
**1694 → 95 ms**, p95 **6048 → 727 ms**, errors 2 → 0. `pytest tests/dms`
339 s → 156 s.
- fresh DuckDB connection per question (~500 ms) → one cached read-only instance
  per process, cursor per caller. A read-write open **evicts** the cached reader
  first — DuckDB refuses two connections to one file with different
  configurations, and without eviction the cached reader locks the writer out of
  its own process (caught by the suite, fixed).
- `CREATE TABLE IF NOT EXISTS` + `CREATE INDEX` script on **every** query
  (~440 ms, maintaining an index that is never read) → once per process
- `Path.resolve()` / `mkdir()` per query → once
- `table_row_counts` / `preview_table` are pure reads and no longer take the
  write lock

**Root cause found for the documented flaky golden benchmark.** `STATUS.md`
recorded the cause as unestablished and suspected `packs/data/dms_ops.db`
(SQLite). It is `data/dms_demo.duckdb`: DuckDB takes an **exclusive** file lock
for read-write connections, so a live API process locks the benchmark out —
`IO Error: … used by another process. File is already open in … (PID 27532)`.
`get_connection(..., read_only=True)` + `DMS_READ_ONLY_QUERIES` fixes it (3
consecutive clean runs with the server up). The same flag is the prerequisite for
running more than one reader process — writer caveat documented in the audit.

**Docs:** `docs/dms/ROUTER_STATES.md` (complete two-router state map, live-probed,
including the finding that `query_skill` has 42 stored skills and 0 retrievals),
`docs/dms/FOUNDATION_AUDIT_2026-07-27.md` (layer-by-layer vs Databricks/Snowflake,
measured; the lakehouse is `built` but holds zero tables and the answer engine
does not read from it).

**Tests:** `test_destructive_intent.py` (30 cases), `test_vocabulary_normalization.py`
(invariants: comparisons, directions, numbers and entities must survive
normalization). Suite **668 passed, 6 skipped, 0 failures** with
`DMS_READ_ONLY_QUERIES` both ON and OFF.

## Seek learning UI + G2.3 Claude handoff — 2026-07-27

- Seek UI: `value_why`, learned chip, Accept/Dismiss → `/outcome`, history, Not audited
- Proxies: `/api/cortex/goals/{id}/outcome`, `/values`
- G2.2 acknowledged SHIPPED; next Claude locked to G2.3 OSR
  `docs/dms/packets/CURSOR_TO_CLAUDE_G2_3_OSR_2026-07-27.md`
- `NEXT_LANES.md` refreshed

## Seek UI + G2.2 Claude handoff — 2026-07-26

- AirGPT Platform **Seek** page: bind `EnterpriseGoal` → Seek now → assumptions + proposals
- Proxies: `/api/cortex/goals*`, `/api/engine/seek` (+ cortex_client helpers)
- G2.0/G2.1 acknowledged SHIPPED (Claude); next packet
  `docs/dms/packets/CURSOR_TO_CLAUDE_G2_2_ACTION_VALUE_2026-07-26.md`
- Standing continue file: `docs/dms/packets/NEXT_LANES.md`

## Cursor lane — Routines/Apps UI + G2 Claude handoff — 2026-07-26

- AirGPT: Routines page → Cortex draft/preview/Create (`/api/cortex/routines*`)
- AirGPT: Apps hub Cortex packages → `about` / `explained_reasons` / Dockerize (`/api/cortex/apps*`)
- `cortex_client` helpers + clipdrop proxies (namespaced away from AirGPT `/api/apps` ports)
- Removed redundant `monkeypatch.chdir` from DMS route fixtures
- Claude build packet: `docs/dms/packets/CURSOR_TO_CLAUDE_G2_SEEK_2026-07-26.md` (G2.0/G2.1)

## G2 plan — enterprise gen-cFSM loop — 2026-07-26

- **Plan only (no runtime):** `docs/strategy/ENTERPRISE_GEN_CFSM_LOOP_PLAN.md`
- **Key idea:** proactive-first (actively seek ethical enterprise goal; reactive ingress secondary)
- Open-set interrupt path + JEPA action-value + DAG gen + ActionEvent compress/uplink +
  pattern-armed assist + signed update port / minimal OAuth
- Wired: `CORTEX_FINAL_GOAL.md`, PARKING_LOT **P21**, `STATUS.md`, `P0_INDEX.md` G2,
  G1 continuation, master-plan H3 bridge
- **Next code when owner asks:** G2.0 → G2.1 (seeker + silence litmus)

## Oracle-scale E0 — engine unlock + memory/A2A/MCP — 2026-07-24

- **A1 Autostart:** `scripts/install_engine_autostart.ps1`, hardened `start_cortex_engine.ps1` (pid/url hint, DryRun, port 8010); AirGPT `cortex_client.ensure_engine` / `spawn_engine` with `CORTEX_AUTOSPAWN`
- **A2 Run plan:** `CortexOS/execution/run_plan.py` + `POST /api/engine/run` — dispatches dag/rag/memory/ontology; marketplace → `adapter_unavailable`
- **A3 RAG DAG:** `RAG_RETRIEVE` / `RAG_RERANK` / `RAG_ANSWER` nodes + Modular-RAG templates (basic/high/max) in `CortexOS/rag/{lexical,templates}.py`
- **A4 Memory:** `factory.get_store` (RawKnn), `MemoryContextProvider`, `semantic_cache`
- **A5 A2A:** in-process runtime + `POST /a2a/messages`; DAG `A2A_CALL` executor
- **A6 MCP (read-only):** `GET /mcp/tools`, `POST /mcp/call` — answer_engine / lakehouse / agent.status
- **AirGPT B1–B4:** optional rerank (`AIRGPT_RERANK=1`), adaptive depth from benchmark, sqlite-vec install helper, citation chips + files-surfed + stream-guarded confirms

## B3 — F7 remainder hardening — 2026-07-22

- **CI:** `.github/workflows/rls.yml`, `.github/workflows/secrets.yml`, secrets step in `test.yml`
- **Hooks:** `.githooks/pre-commit` + `scripts/install_git_hooks.ps1`
- **Deps:** `psycopg[binary]` on `[postgres]`; `[agents]` for DBOS
- **Reversible wire:** `secure_message` / classify / NL prompt → `secure_reversible`
- **RBAC:** brain + memory + engine; RLS GUC stamp from `Caller` via `set_rls_context`
- **C-SEC-8:** stripped `__future__` from 7 FastAPI route modules
- **Intake:** guard `depth_map` + size budget on estimate-dims
- **Tests:** `tests/dms/test_b3_f7_remainder.py`

## B1 S1 — DBOS durable resume (smallest) — 2026-07-22

- **Resume path:** `packs/dms/agents/employee.py` — detect / draft / publish / reject as
  durable steps; ops-DB checkpoints always (`dms_agent_run_steps` + `workflow_id` /
  `last_step` on `dms_agent_runs`). Re-enter with same `workflow_id` after draft does
  **not** re-draft; `approve_run` publish is idempotent (one `report.md`).
- **Optional DBOS:** `[project.optional-dependencies] agents = ["dbos>=2.28.0,<3"]`
  (poetry extra `agents` mirrored). `packs/dms/agents/dbos_runtime.py` configures SQLite
  system DB, `run_admin_server=False` under pytest / `DBOS_RUN_ADMIN_SERVER=0`. Without
  `dbos`, sync path + ops checkpoints still resume.
- **Anti-scope held:** no Temporal; no autonomous publish; detectors stay LLM-free.
- **Test:** `test_workflow_resume_after_kill` unskipped (ops-DB + optional DBOS destroy/
  relaunch). `@agent` chat dispatch remains skipped (B2).

## F8 — Tool-call vertical slice (export_pptx) — 2026-07-22

- **Host shim:** `packs/dms/actions/export_pptx.py` — stdlib `zipfile` minimal OOXML PPTX
  (`[Content_Types].xml` + `ppt/slides/slide1.xml` title from params). No `python-pptx`.
- **Runner:** `CortexOS/execution/tool_runner.py` — `ALLOWLIST={"export_pptx"}`, param sanitize
  via `injection_guard` + `pii.redact_for_prompt`, compliance
  `packs/dms/compliance/tool_call_rules_v1.yaml` (title required), writes only under
  `outputs/<actor>/<run_id>/`, ledger `action.tool_call` / `action.tool_call_denied`.
- **DAG:** `dag_runner.execute_tool_call_node` — `TOOL_CALL` no longer raises
  `UnsupportedDAGNodeKind`.
- **API:** `POST /dms/actions/{tool}` steward+; `GET /dms/actions` viewer+ — registered in
  `app.py`.
- **Tests:** `tests/dms/test_tool_call.py` — allowlist deny, viewer 403, steward success +
  ledger, path escape deny.

## Claude Code security C-SEC-1..8 — 2026-07-22

- **C-SEC-1 reversible PII:** `packs/dms/security/reversible.py` — `secure_reversible()`
  composes the audited harness ∘ TokenVault, flag-gated (`DMS_REVERSIBLE_PII`). Flag off =
  byte-identical to the one-way gate; blocked input never creates a vault; regex floor still
  catches what a blind detector misses. `tests/security/test_secure_reversible.py` (8).
- **C-SEC-2 RLS proof:** `packs/dms/sql/007_rls_ledger_force.sql` (FORCE RLS) +
  `tests/dms/test_rls_blocks_out_of_scope_read.py` (skips ≠ pass without `DMS_LEDGER_DSN`) +
  `docs/security/RLS_PROOF.md` (CI sketch). Viewer cannot read steward-only / foreign-tenant rows.
- **C-SEC-3 SOPS + scanner:** `scripts/secrets_scan.py` (`--staged`), `.sops.yaml`,
  `secrets/dms.env.example.yaml`, `.gitignore` hardening. Clean tree = 0 findings;
  planted secrets caught. `tests/security/test_secrets_scan.py` (4).
- **C-SEC-4 filetype choke:** `packs/dms/security/intake_policy.py` wires `filetype_guard`
  before photo + ingest (`ingest_routes`, `loader`, `vision/intake`, `warehouse_routes`);
  exe-as-csv/png rejected before disk. `tests/security/test_intake_filetype_wiring.py` (5).
- **C-SEC-5 crypto/transport memo:** `docs/security/CRYPTO_TRANSPORT_MEMO.md` — AEAD accept
  w/ key-separation contract; egress-allowlist gap + default-deny design.
- **C-SEC-6 WASM honesty:** `tests/security/test_wasm_honesty.py` — kill-switch, no-WASI,
  fuel accounting proven; adversarial modules honestly skipped (scaffold ≠ Firecracker).
- **C-SEC-7 publish rail:** `tests/dms/test_agent_publish_rail.py` — detectors have no LLM;
  no publish after reject; below-bound never fires.
- **C-SEC-8 __future__ sweep:** ranked 10-module fix list for Cursor (mechanical).
- **NEVER-TOUCH choke-points untouched; adversarial suite green before/after.** Suite: 260
  passed, 8 skipped. Hand-back: `docs/dms/packets/CLAUDE_CODE_SECURITY_HANDBACK_2026-07-22.md`.

## Research wave A1–A5 + truth-ground — 2026-07-22

- **Findings (parallel explore):** `docs/research/findings/{S1_DBOS_RESUME,S2_BROKER_SHORTLIST,B1_STRESS_SUITE,S1_TOKEN_BUDGET,P0_SECURITY_GAPS}.md` + `P0_INDEX.md`
- **Truth map:** `docs/dms/TRUTH_GROUND_MAP.md` — feature→file→test→state + cross-app links
- **Claude Code packet:** `docs/dms/packets/CLAUDE_CODE_SECURITY_PACKET.md` — high-dimension security (RLS, SOPS, vault wire, WASM)
- **ARCHITECTURE.md** updated: Q1/Q2/L1/L2/S0/S1-core marked shipped; remainders listed honest
- **Verdicts:** DBOS for S1 resume; NATS JetStream for S2 V1; detect=0 LLM forever

## S1 smoke + stream stress re-verify — 2026-07-22

- **S1 tests:** `tests/dms/test_s1_agents.py` — detector pure SQL, approval gate, publish artifact, ledger chain, API RBAC (DBOS resume + @agent chat deferred/skipped)
- **Stream stress:** `python -m bench.stress --scenario stream` → ~379 ev/s @ 8 threads, 0 errors (buffer concurrency fix holds)
- **Q2 bridge:** narrow legacy fallback for `\b(delayed|late)\b` ranked queries; abstain copy restores "DMS semantic layer"
- **Synced:** fast-forwarded `dms-integrated-engine` to wave1 pull (`4fb30ee`)

## Integrate — dms-v2 + engine/lakehouse — 2026-07-21

- **Base:** latest `origin/dms-v2` (F6 PASS + F7 RBAC + portable demo)
- **Ported from `netie-engine-up`:** engine registry, memory plane, AirGPT sidecar, L0 DuckLake, accuracy bench
- **From `dms-f6-phase0`:** `docs/dms/PHASE0_PLAN.md`, honest `ARCHITECTURE.md` (F3–F6 Shipped)
- **App:** `/api/engine/*`, `/api/memory/*`, `/dms/lakehouse/*`, sidecar routes wired in `app.py`
- **Note:** chat UI remains F2 governed threads (+ F5 gate); engine APIs are live for AirGPT/hosting
- **Tests:** accuracy core xfail until alert column cleaning (P6); suite otherwise green

## Gate F5 — PASS 2026-07-03

- Supervisor verified: all 6 `test_gate.py` checklist tests by name; F3 classify PII case green
- Local re-run: **141 passed, 4 skipped**; supervisor sandbox 133 passed (ML-dep files excluded)
- Next: **F6** skill capture (consented, opt-in) — see BUILD_PLAN § FEATURE 6

## Gate F6 — PASS 2026-07-03

- Supervisor verified all 4 `test_skill_capture.py` tests by name; ledger events confirmed in code
- Known gap (client `actor`) addressed in F7 remainder RBAC slice
- Next: F7 remainder completion → F8

## F7 remainder (RBAC slice) — 2026-07-03

- **Auth:** `packs/dms/security/api_auth.py` — `X-API-Key` / Bearer → viewer/steward/admin
- **Rate limit:** `packs/dms/security/rate_limit.py` — 429 on `/dms/*` when bucket exceeded
- **Routes:** `skill_routes.py` — steward+ for config/deactivate/complete; actor from key
- **Demo:** UI role switcher maps to demo API keys; `run_demo.ps1` sets `DMS_API_KEYS`
- **Tests:** `tests/dms/test_f7_rbac.py` (8) — **153 passed, 4 skipped** total

## F6 — Skill capture — 2026-07-03

- **Capture:** `packs/dms/skills/capture.py` — opt-in (`DMS_SKILL_CAPTURE_ENABLED`), gate=pass + outcome=success only
- **Schema:** `packs/dms/sql/006_dms_skills_v0.sql` — `dms_skills` + task event outcome columns
- **Suggest boost:** `suggest(state, trigger_text=...)` — `w4*skill_match` from captured skills
- **API:** `CortexOS/api/skill_routes.py` — list, config toggle, complete, deactivate
- **UI:** `demo/dms-ui/app/skills/page.jsx` — steward admin view + capture on/off
- **Ledger:** `skill.captured`, `skill.deactivated` events
- **Tests:** `tests/dms/test_skill_capture.py` (4) — **145 passed, 4 skipped** total

## Gate F4 — PASS 2026-06-26

- Supervisor verified: F4 task suggest, Ponytail, Brain generative routes, 134 tests green
- Next: F5 compliance gate (see section below when shipped)

## F5 — Compliance gate — 2026-06-26

- **Rules:** `packs/dms/compliance/dms_rules_v1.yaml` (quote, pickup, outbound verify)
- **Gate:** `packs/dms/tasks/gate.py` — `check_task()`, value threshold Python post-rule
- **Extract:** `packs/dms/tasks/extract.py` — LLM/heuristic extract only; rules decide
- **Migration:** `packs/dms/sql/005_task_events_v0.sql`
- **API:** `CortexOS/api/task_routes.py` — gate/check, choose, acknowledge
- **PII fix:** `classify()` runs `secure_for_prompt()` before all paths (Gate F4 conditional)
- **UI:** chat verdict banner, brain gate inline; `demo/dms-ui/lib/api.js` restored
- **Tests:** `tests/dms/test_gate.py` (6) — **141 passed, 4 skipped** total

## F4 + Ponytail + Brain — 2026-06-26

- **F4 tasks:** `packs/dms/tasks/suggest.py`, `learn.py` — rule T0 + history T1 + optional LLM T2 rank
- **Ponytail:** `CortexOS/ponytail/middleware.py` — prefetch, compress, route, cache, security gate, ledger
- **Brain:** `packs/dms/generative/brain.py` — chart, CSV, email, WhatsApp, analysis, CEO report
- **API:** `CortexOS/api/brain_routes.py` — `/dms/brain/*` (12 routes)
- **UI:** `demo/dms-ui/app/brain/page.jsx` + Sidebar BRAIN nav
- **Scripts:** `scripts/verify_all.ps1`, `scripts/git_push_all.ps1`
- **Tests:** F4 (12), Ponytail (9), generative (12) — **134 passed, 4 skipped** total
- **CI:** import smoke for F4/Ponytail/Brain in `.github/workflows/test.yml`

## F3 + Security wave — 2026-06-26

- **Classify:** `packs/dms/classify/intent.py` — warehouse intents, sentiment, psychological_state
- **Security:** `injection_guard.py`, `scam_guard.py`, `prompt_harness.py` — pre-model gate
- **WASM:** `CortexOS/execution/wasm_isolate.py` — fuel-limited sandbox
- **Persona:** `packs/dms/persona/profiles.py` — respond.io wedge routing
- **GPU:** `scripts/setup_gpu_env.ps1` — PyTorch cu132 + optional Qwen
- **Tests:** adversarial corpus (15 cases), F3 classify, WASM — 103 passed total
- **Research:** `docs/research/respond_io_analysis.md`

## F1 — Postgres ledger hardening — 2026-06-26

- **Migration:** `packs/dms/sql/002_ledger_postgres.sql` — append-only trigger, advisory lock docs
- **Backend:** `packs/dms/audit/ledger.py` — dual backend (SQLite default, Postgres via `DMS_LEDGER_DSN`)
- **Serialization:** `pg_advisory_xact_lock` + `FOR UPDATE` on tail row (Postgres); `BEGIN IMMEDIATE` (SQLite)
- **Tests:** `tests/dms/test_f1_ledger.py` (3 SQLite + 3 Postgres skip-without-DSN)

## F2 — Governed chat foundation — 2026-06-26

- **Backend:** `packs/dms/chat/threads.py` — `create_thread`, `append_message`, SQLite `dms_threads` / `dms_messages`
- **Ledger:** `thread.created` on thread create; `message.inbound` on inbound append
- **Migration:** `packs/dms/sql/004_chat_v0.sql` (Postgres + RLS)
- **API:** `CortexOS/api/chat_routes.py` — `POST /dms/threads`, `POST/GET /dms/threads/{id}/messages`
- **UI:** `demo/dms-ui/app/chat/page.jsx` + Sidebar CHAT nav
- **Tests:** `tests/dms/test_f2_chat.py` (3 tests)

## F7 — Security hardening (minimal) — 2026-06-26

- **PII:** `packs/dms/security/pii.py` — detect + `redact_for_prompt` → `[REDACTED:type]`
- **Crypto:** `packs/dms/security/crypto.py` — AES-256-GCM envelope (`encrypt_field` / `decrypt_field`), master key from `DMS_MASTER_KEY` (32-byte base64)
- **RLS:** `packs/dms/sql/003_rls_policies.sql` — steward vs viewer role policies on warehouse tables + audit ledger
- **Choke-point:** `CortexOS/dms/query_service.py` — `_build_nl_query_prompt` wraps all NL query model input
- **Tests:** `tests/dms/test_f7_security.py` (3 tests)
- **Debt (not in scope):** SOPS+age secrets management; token-bucket rate limiting on `/dms/inbox` and auth endpoints

## V1 — Dimensioning + free-space — 2026-06-26

- **Backend:** `packs/dms/vision/dimension.py` (reference-marker + lidar paths, `VISION_MODEL`/`DEPTH_SOURCE` placeholders, generation-model guard)
- **Backend:** `packs/dms/vision/space.py` (occupied/free volume per bin)
- **Store:** `warehouse_store.py` — `get_location_by_id`, `update_item_dims`, dims JSON parse
- **Intake:** suggested dims on intake; `confirm_item_dims` writes fact + ledger `item.dimensioned`; oversize requires `gate_approved`
- **API:** `POST /dms/items/estimate-dims`, `POST /dms/items/{id}/confirm-dims`, `GET /dms/locations/{id}/space`
- **UI:** warehouse page — confirm-dims step after intake; bin free-space display
- **Tests:** `tests/dms/test_v1_dimension.py` (4 tests)
- **Smoke:** `pytest tests/dms/test_v1_dimension.py -q` + full suite 77 passed, 1 skipped

## V0 — Warehouse spine — 2026-06-25

- **Tables:** `dms_locations`, `dms_items`, `dms_movements` (+ F1 `dms_audit_ledger` in SQLite ops DB)
- **Migration:** `packs/dms/sql/001_warehouse_v0.sql` (Postgres RLS policies)
- **Backend:** `packs/dms/vision/` (locations, intake, movement, warehouse_store)
- **F1:** `packs/dms/audit/ledger.py` (hash-chained append + verify)
- **F7:** `packs/dms/security/photo_sanitize.py` (EXIF GPS strip)
- **API:** `CortexOS/api/warehouse_routes.py` — intake, scan-move, location tree, QR PNG label
- **UI:** `demo/dms-ui/app/warehouse/page.jsx`
- **Tests:** `tests/dms/test_v0_warehouse.py` (6 tests)
- **Deps:** `qrcode`, `pillow` in `[dms]` extra
- **Smoke:** `pytest tests/dms/test_v0_warehouse.py -q` + full suite 73 passed

## Debt (named — do not skip)

- **Postgres ledger CI:** Run F1 Postgres tests in CI with `DMS_LEDGER_DSN` or manual gate proof
- **F7 remainder:** SOPS+age secrets; token-bucket rate limiting on inbox/auth
- **Ontology (P1):** Condition not met — see PARKING_LOT.md

## Governance — 2026-06-25

- Files: `docs/`, `.cursor/rules/`, `.cursor/skills/`, `.cursor/AGENTS.md`, `.cursor/hooks/`
- Repo reorganized; planning docs under `docs/dms/`
- Smoke: DMS tests pass (`pytest tests/test_dms/`)

## CORTEX-289 C-STAMP -- 2026-10-05

Contract `/v1/contract/ask` L2 answers now copy `served_provider` and
`served_model` from the actual FreeRoute response RouteStamp, including
fallback-model mismatches. An L2 SQL response without both fields is refused
as `L2_ROUTE_STAMP_MISSING`; configured, requested, and pinned models are never
used as substitutes. Non-contract and non-L2 answer behavior remains unchanged.

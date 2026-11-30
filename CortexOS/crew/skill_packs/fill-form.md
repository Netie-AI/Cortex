Fill-form: Cortex fills the open form. Prompt is "Fill in the form for me". Cursor writers do not type widgets.

When: PDF Fill & Sign in Netie Space, a browser form, or any on-screen application form.

Loop (live `agent_task` + this pack. Do not vendor DeepSeek Harness / LangGraph / n8n):

1. cortex_ask / `/api/memory` query+assemble for the operator's facts. Empty store = abstain. Never invent PII.
2. Pick ONE driver. Stop at the first that fits:
   - Chrome DOM -> Playwright MCP
   - Space WPF / other OS window -> UACC
   - Confirm HUD / evidence -> Pointer `reviewPlan`
   - Laptop cannot see the screen -> named cloud computer worker only
   Never dual-drive UACC + Pointer. Never unattended Pointer.
3. Fill related boxes only. Skip unrelated / already-correct fields.
4. Unknown or low-confidence field: enquire the operator. Then `/api/memory/upsert`. Then continue. Do not guess.
5. Mutating click/type waits for operator confirm (Crew computer-control policy). If denied, say what was denied. Do not pretend it ran.
6. After apply: report which fields were filled, which were skipped, which were asked.

Denied:
- Silent EP FORM / offer fill
- Space ChatPanel widget `PostWebMessage` (waits Space#3 disclose, still not this skill's API)
- Growing Space `fill-profile.bin` into an object store
- A second orchestrator (DeepSeek Harness as product, LangGraph, n8n)

Facts stay Cortex `/api/memory`. Passwords stay OpenVault.

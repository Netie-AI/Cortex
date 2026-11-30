# Crew UI ChatGPT/CRM arrangement

keywords: [crew-ui, chatgpt, crm, new-chat, settings, details, :8020]
main_idea: Crew chrome now follows ChatGPT (left chats, centered thread, Settings) plus a CRM Details drawer. Constructor tokens kept. R-0011 unread strings stay in HTML.

cite: docs/subagents_findings/2026-09-11_crew-ui-visual.md
cite: CortexOS/constructor_skin/index.html

## Stolen wording

- New chat / Search chats / Chats / Settings (ChatGPT)
- Details / People / Tasks / Inbox (CRM record sidebar)
- Specialists folded; composer is type + Send

## How to use

1. Pick a chat or New chat.
2. Type in the box, Send.
3. Settings (rail bottom) for keys / Teach / this computer.
4. Details (header) only when you need People / Tasks / Inbox.

## Verify

- Cortex pack: 450 passed, 1 skipped (~35s). Log `.tmp/crew_chatgpt_pack.txt`
- Hard-refresh `http://127.0.0.1:8020/` for `crew.css?v=41`. Do not kill `:8020`.

Pinned strings and `$()` ids unchanged. Guaca/Rakazo CSS still banned.

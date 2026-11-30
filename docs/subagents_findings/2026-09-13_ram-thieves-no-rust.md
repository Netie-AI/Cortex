---
keywords: [RAM, Grok-Bot, Cursor-renderers, docker-startup, uv-uacc, no-rust, P20]
main_idea: Cursor is 2.1 GB across 42 processes, not 1 GB. Product python is ~200 MB. Do not rewrite in Rust. Killed Grok Bot, uv MCP dupes, empty powershell, Docker autostart.
date: 2026-09-13
---

# RAM thieves -- no Rust rebuild

PREFLIGHT: HIT uacc-skill-eval (P20 parked), crew-uacc-any-model (uv torch), powershell-popup-backstage.

## Who

| App | WS | Verdict |
|-----|----|---------|
| Cursor.exe x42 | 2.1 GB | Real hog. Task Manager 1 GB is one renderer. 13 renderers. |
| Defender / svchost / compression | ~1.2 GB | OS. Leave. |
| Chrome + Edge + WebView | ~1.0 GB | Browser + Teams/WhatsApp/Copilot. |
| Product python (OV/8010/8020/8090/8040/clipdrop) | ~200 MB | Efficient. Not the leak. |
| Grok Bot Electron | was ~200-650 MB | Useless third AI desktop. Killed. |

## Killed this tick

Grok Bot tree. uv-cache uacc (Crew already has installed uacc-mcp.exe). windows-mcp uv while armed=false. Four empty explorer powershell.exe. HKCU Run Docker Desktop removed (daemon was already down).

## Not killed

Live :5000 :8010 :8020 :8040 :8090 :8765. Cursor. ATE :5174/:8766 (Eugene repo, ~12 MB). Playwright MCP.

## Improve

Do not add Rust/Go (P20, would eat the last 0.5 GB). Do not rewrite DMS/Crew. Next RAM win is closing extra Cursor agent chats, then Chrome tabs, then Phone Link / WhatsApp if unused.

DMS :8090 was 3 MB swapped (health timeout). After Grok kill it paged back to 39 MB.

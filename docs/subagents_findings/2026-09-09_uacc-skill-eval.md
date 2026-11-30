---
keywords: uacc-eval, ram-96, ingest-parallel, p20-rust, golang, computer-use, onenote, excel
main_idea: Live UACC can list windows and tiny JPEG capture. RAM 95.9 percent. Skill index is <200ms. Do not add Rust/Go runtimes. Overlap github+web ingest with ThreadPoolExecutor (already the Crew pattern).
date: 2026-09-09
kind: eval
product: Cortex
---

# Eval - skill search + UACC can, Rust/Go cannot on this laptop

PREFLIGHT: HIT cowork-skill-files + P20 (Rust only after measured >10 percent hotspot).

## Use (live UACC, read-only)

- `get_system_info`: Windows 11, 16 CPU, RAM 13.7 GB, **95.9 percent used, 0.6 GB free**, CPU 51.6 percent.
- `list_windows`: 25 windows. OneNote, Excel Book1 (minimized), Word, Explorer, Chrome, Claude.exe all present. Attach-only is possible.
- `screenshot` JPEG 200x120 save_path: ok. Full PNG would fight S-0002.

Did not click/type (mutating + R-0015 + grant epic still queued).

## Efficient?

| Path | Result |
|------|--------|
| Crew skill_index of shipped packs | CPU microseconds-to-ms, not a P20 hotspot |
| Local ~/.claude plugin SKILL.md glob | I/O, still sub-second |
| ingest github_search then web_search | two sequential HTTP waits; **this** is the waste |
| UACC screenshot | fine if JPEG+region+save_path; deadly if full PNG at 96 percent RAM |
| Rust or Go sidecar | **would consume the last 0.6 GB** |

Bottleneck is RAM + network wait + screenshot size. Not Python GIL on 23 markdown files.

## Improve

- ingest.py: ThreadPoolExecutor max_workers=2 (same as `github.py` / `desk.py`). Stdlib. No new language.
- computer-use.md: JPEG region + save_path when RAM above 90 percent.
- P20 Rust/Go: still parked. Condition not met. Do not spawn a skill-indexer binary.

cite: distill: skill_distill/captures/2026-09-09_cowork_skill-files.md

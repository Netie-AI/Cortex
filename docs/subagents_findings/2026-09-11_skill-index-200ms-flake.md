---
keywords: [pytest, skill_index, rust-hotspot, FLAKE, 200ms, test_computer_use_eval, -x]
main_idea: Packed crew pytest -x stopped at test_skill_index_of_shipped_packs_is_not_a_rust_hotspot 1171ms vs <200. Isolated rerun 1 passed in 0.33s, run 2 in 0.17s. Not a P20 hotspot. Do not add Rust/Go. Do not loosen the bound in crew WIP.
---

# Skill-index 200ms bound flake -- 2026-09-11

PREFLIGHT: HIT `2026-09-09_uacc-skill-eval`.

Packed `tests/test_crew` with `-x` died at test 50:

`tests/test_crew/test_computer_use_eval.py::test_skill_index_of_shipped_packs_is_not_a_rust_hotspot`
assert 1171.7 < 200

That is wall time of `build_index(PACKS_DIR)` (24 markdown files), not a second runtime.

Isolated rerun, same venv, no product edit:

- run 1: 1 passed in 0.33s
- run 2: 1 passed in 0.17s

Constructor tests never ran because `-x` stopped. Resume with `-k "not test_skill_index_of_shipped_packs_is_not_a_rust_hotspot"` after a one-nodeid confirm.

Do not add Rust/Go. Do not loosen `< 200` in the same diff as crew WIP.

# Crew operator UI design audit (original files only)

**Keywords:** crew-ui, crew.css, index.html, r-0011, inspector-tabs, rail-actions, composer, constructor_skin, redesign, test-pinned

**Main idea:** Crew's 3-pane shell is sound; the pain is weak hierarchy (rail gear dump, flat inspector lists, mono-everywhere), not missing pages. Redesign stays in `CortexOS/crew/ui/index.html` + `crew.css`, distills Constructor color/type/spacing tokens only, and keeps all JS class names and R-0011 `unread` first-paint strings that `test_server.py` pins.

---

## 1. Top 8 visual / UX problems

| # | Problem | Where | Why it hurts |
|---|---------|-------|--------------|
| 1 | **Rail actions are one undifferentiated stack** — provider chip, search, and five identical `.gear` buttons share the same visual weight with no section labels or grouping. | `index.html:17-24`, `crew.css:128-142` | Operators cannot scan "navigate" vs "configure" vs "teach"; everything reads as secondary chrome. |
| 2 | **Inspector head is overcrowded** — "Desk" title, four centered tab pills, and a `[` collapse control compete in one row; the Crew tab then repeats an `h2` "Crew" inside the pane. | `index.html:59-73`, `crew.css:370-385` | Tab model is right but hierarchy is muddy; duplicate headings waste vertical space in a narrow column. |
| 3 | **Type scale is inverted** — body copy in composer is `0.925rem` while status, chips, tabs, and message metadata default to `0.62-0.68rem` mono. | `crew.css:195-199`, `244-245`, `318-344`, `383-384` | The transcript (primary) looks smaller/weaker than chrome; long inspector dumps feel like footnotes. |
| 4 | **Quiet / dim text fails contrast on green-black panels** — `--quiet` and `--dim` sit on `#161c17` / `#161816` without enough separation from borders. | `crew.css:14-15`, `71-73`, `365`, `400`, `464` | Rail search placeholder, inspector section labels, and `.empty` idle copy are hard to read at a glance. |
| 5 | **Inspector Work/Ops blocks are visually identical list dumps** — `.routines-row`, `.mcp-row`, `.wire`, and `.plugin-row` share thin bottom borders and no card grouping. | `crew.css:292-301`, `454-461`, `492-493`, `643-648` | Plan, tickets, desk, queue, and MCP read as one scrolling wall; operators cannot find HITL vs ops telemetry. |
| 6 | **Pane head action bar lacks priority** — conn chip, engine chip, run status, A-/A+, Activity, and Cancel are all `.ghost` pills with similar size. | `index.html:34-41`, `crew.css:188-198` | Live/reconnecting and "cancel run" should dominate; text-size toggles should recede. |
| 7 | **Message roles are poorly distinguished** — assistant answers use mono + `--note` amber, same family as agent wire traffic; only user bubbles get a distinct fill. | `crew.css:255-263` | Manager replies look like tool/agent output; scanning "who said what" costs extra effort. |
| 8 | **Composer role row mixes hint prose and chips** — `detectBit` renders inside `.empty` above chips in the same flex wrap. | `index.html:647-652`, `crew.css:312-317` | Long detect/unread strings push chips off-screen; chip row should be actions-only with hint separated. |

**Secondary (not in top 8):** collapse affordance is a literal `[` (`index.html:13,67`); inline styles bypass tokens (`index.html:16,27,800`); peek-collapse at 2.6rem rail width (`crew.css:730-735`) hides labels without tooltips.

---

## 2. CSS classes / ids JS paints (must keep)

### Toggled via `classList` / `className`

| Class / pattern | Set by |
|-----------------|--------|
| `toast`, `toast--bad`, `toast--warn`, `out` | `toast()` |
| `msg`, `msg {role}`, `draft`, `assistant`, `user`, `agent`, `tool`, `system` | `msgNode()`, `draftNode()` |
| `pane__scroll`, `empty` (on `#log`) | `renderLog()`, `boot()` |
| `chip`, `chip empty` | `setProvider()` |
| `rail__body`, `rail__hideable`, `empty` (on `#spaces`) | `renderSpaces()` |
| `space`, `space active`, `ord` | `renderSpaces()` |
| `empty` (many inspector nodes) | render*paint* functions |
| `role-chips`, `role-chips empty`, `role-chip`, `role-chip--hit` | `renderRoles()` |
| `agent`, `agent--on`, `orb`, `orb thinking` | `renderAgents()` |
| `warn` | `renderMcp()` on `#mcpMaster` |
| `inspector__body`, `inspector__body empty` | `renderPlugins()`, `runSearch()` |
| `conn`, `conn off` | `setConn()`, `renderEngine()` on `#engineChip` |
| `ghost`, `ghost on`, `ghost danger` | `renderFocus()`, `toggleActivity`, confirm buttons |
| `rail--pinned`, `rail--closed` | `toggleRail` handler |
| `inspector--pinned`, `inspector--closed` | `toggleInsp` handler |
| `insp-tab`, `insp-tab is-on` | inspector tab clicks |
| `open` | palette, settings, plugins, host, teach, voice scrims |
| `drop-veil`, `drop-veil on` | drag/drop veil |
| `on` | provider chain rows, plugin connected state |

### Painted in `innerHTML` (class strings in templates)

`who`, `bubble`, `fold`, `fold__body`, `stamp`, `pill`, `badge`, `code`, `wire`, `empty`, `gnode`, `confirm`, `deny`, `approvals__head`, `mcp-row`, `routines-row`, `plugin-row`, `plugin-mark`, `field`, `palette__hit`, `on`

### Structural ids referenced by `$()` (do not rename without JS edits)

`rail`, `toggleRail`, `providerChip`, `openSearch`, `spaces`, `spaceTitle`, `conn`, `engineChip`, `runStatus`, `log`, `jump`, `approvalBar`, `roles`, `input`, `send`, `insp`, `toggleInsp`, `inspTabs`, `agents`, `todos`, `skills`, `graph`, `activity`, `confirms`, `tickets`, `desk`, `routines`, `mcpMaster`, `mcp`, `engine`, `wakes`, `queue`, `controlFrame`, `toasts`, `takeover`, `takeoverTitle`, `takeoverArgs`, `takeoverDone`, `takeoverApprove`, `takeoverDeny`, `palette`, `searchQ`, `searchHits`, `teach`, `skillName`, `skillBody`, `saveSkill`, `closeTeach`, `voice`, `voiceStatus`, `closeVoice`, `host`, `hostStatus`, `hostThis`, `hostOff`, `plugins`, `closePlugins`, `pluginSearch`, `pluginList`, `settings`, `keysForm`, `providerChain`, `closeSettings`, `saveKeys`, `dropVeil` (created in script), `draftMsg` (dynamic), `clearFocus` (dynamic), `focusBar`, `toggleActivity`, `cancelRun`, `uiSmaller`, `uiBigger`, `importHint`

---

## 3. Tests pinning HTML/CSS / first-paint strings

Primary source: `tests/test_crew/test_server.py::test_ui_index_is_served`.

### CSS tokens / selectors (GET `/crew.css`)

- `--rail-w`
- `inspector--closed`
- `role-chip--hit`
- `pointer-events: none`
- `drop-veil`
- `hover: hover` (peek-collapse media query)
- `#engine.empty`, `#skills.empty`, `#roles.empty`, `#agents.empty`, `#confirms.empty`, `#spaces.empty`, `#providerChip.empty`, `#searchHits.empty`, `#hostStatus.empty`, `#log.empty`
- `--note`

### HTML class names

- `crew.css`, `drop-veil`, `role-chip--hit`, `rail--pinned`, `inspector--pinned`, `class="takeover"`, `class="chip empty"`, `composer`, `composer__input` (count == 1)

### First-paint / honesty strings (must stay verbatim or tests break)

```
providers unread
skills unread
tickets unread
desk unread
routines unread
roles unread
agents unread
todos unread
confirms unread
spaces unread
keys unread
mcp unread. GET /crew/mcp not yet.
import unread. GET /crew/import not yet.
import unread. GET /crew/import failed.
detect unread. GET /crew/detect failed.
search unread. GET /crew/search failed.
search none.
Type two characters.
vault unread
computer unread. GET /crew/computer not yet.
computer unread. GET /crew/computer failed.
engine unread
GET /crew/health not yet.
engine unread. GET /crew/health failed.
voice unread
voice unread. GET /crew/voice failed.
voice none. Crew will not fake speech.
transcript unread. GET messages not yet.
transcript unread. GET messages failed.
messages none.
graph none
activity none
>unread</span>
GET /crew/providers failed.
GET /crew/roles failed.
GET /crew/keys failed.
Did not create General
no provider configured
Templates, not a roster
Auto-detect
Control does not start Cortex.
Control does not POST wakes
Crew owns leases
```

### JS patterns pinned

- `apiGet("/crew/health").catch(() => ({ ok: false, unread: true }))`
- `function setConn`, `function paintHost`, `renderEngine`, `matchMedia`
- Must NOT contain: `loading...`, `checking...`, `No agents yet.`, `Nothing here yet.`, `No results`, `stolen.css`, `Spawn the `

Related: `tests/test_crew/test_openvault.py` asserts first-paint providers must not list the vault (server behavior, not CSS).

---

## 4. Constructor skin tokens Crew can distill (not layout)

Source: `CortexOS/constructor_skin/styles.css` (and `index.html` for structure reference only).

| Token / pattern | Value / use | Distill into Crew as |
|-----------------|-------------|----------------------|
| `--black`, `--dark`, `--panel`, `--pop` | `#070707` .. `#161616` neutral stack | Optional alternate surface ladder beside Crew's green-black `--ink`/`--panel` |
| `--border` | `rgba(255,255,255,0.1)` | Softer dividers than Crew's `#2e342e` hex lines |
| `--text`, `--muted` | `#ececec`, `#8a8a8a` | Higher-contrast body/muted pair for inspector labels |
| `--accent` | `#f2f2f2` | Primary label emphasis (vs Crew `--mark` green) |
| `.eyebrow` | `10px` mono, `letter-spacing: 0.16em` | Section kicker style for inspector blocks |
| `h1` | `font-weight: 500`, `1.15rem` | Pane title scale (Crew `h1` is `1rem/600`) |
| `.lede`, `.hint` | `0.8rem`, `line-height: 1.35`, muted | Rail subtitle / import hint density |
| `button` defaults | `border-radius: 8px`, `padding: 0.5rem 0.75rem` | Dialog and gear button rhythm |
| `.confirm-banner` | red border/text `#f2a3a3` | HITL urgency reference (Crew already uses `--stop`) |

**Do not copy wholesale:** Constructor `grid` shell (`196px 1fr 300px`), chat snap rows, stage/canvas — different product surface.

---

## 5. Minimum original-Netie visual plan

Keep the existing 3-pane shell (`rail | transcript+composer | inspector`). No new routes or pages.

1. **Type scale** — Promote pane title and first line of each message to UI sans at `1rem/500`; reserve mono for timestamps, badges, and code. Map inspector section titles to Constructor-style eyebrow (small caps, tracked).
2. **Contrast** — Lighten `--quiet`/`--dim` one step on rail and inspector backgrounds; keep R-0011 unread wells (`#*.empty`) on `--note` wash (already in `crew.css:465-491`).
3. **Rail grouping** — Visually separate: (a) provider + search, (b) settings row (Providers, Plugins, Computer), (c) teach/voice utilities, (d) spaces list. Use subtle section labels, not new components.
4. **Inspector tabs** — Drop duplicate in-pane `h2` where tab already names the section; add tab content top padding; card-wrap `insp-block` clusters on Work/Ops with `--lift` background and `8px` radius (Constructor token).
5. **Rail / inspector actions** — Replace `[` with icon+tooltip collapse; keep `rail--closed` / `inspector--closed` tokens.
6. **Composer** — Split detect hint to its own line above chips; enlarge chip hit targets; strengthen Send vs ghost actions.
7. **Pane head** — Tier 1: conn + engine + run status; Tier 2: Cancel when running; Tier 3: A-/A+ and Activity as icon-only or menu.
8. **Transcript** — Distinct assistant bubble (sans, `--copy`) vs agent wire (mono, tint border); keep `.msg.user` alignment.

All changes stay in `index.html` / `crew.css`; class names in section 2 unchanged unless paired with test updates.

---

## Files

- Write-target: `D:\Cortex\CortexOS\crew\ui\index.html`, `D:\Cortex\CortexOS\crew\ui\crew.css`
- Tests: `D:\Cortex\tests\test_crew\test_server.py`
- Token reference: `D:\Cortex\CortexOS\constructor_skin\styles.css`

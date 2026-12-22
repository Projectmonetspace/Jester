# Jester: architecture

*Started as the Phase 1 proposal; kept up to date as the phases landed. All six phases are built (Dec 2026).*

_Status: **approved 19 Dec 2026** with all four recommendations (§8). Background and sources are in [RESEARCH.md](RESEARCH.md)._

## 1. Principles

1. **One spec, two implementations.** The agent's contract is data in `/spec`: actions, observations, model configs, prompts and HUD states. The Python core (desktop and ADB) and the Kotlin core (Android) both implement it, and the same **conformance fixtures** test both.
2. **Accessibility tree first, pixels second.** Set-of-marks from UIA, AX, AT-SPI or AccessibilityNodeInfo is the default. Native-coordinate models (UI-TARS, Qwen-VL, GUI-Owl…) and OmniParser are fallbacks for apps with no a11y data.
3. **Own the loop, borrow the leaves.** Small agent loop of our own; reuse only permissive leaf libraries (mss, uiautomator2, faster-whisper…).
4. **Light by default.** The base install is small. Voice, OmniParser and ADB are optional extras that load lazily.
5. **The user always wins.** Physical input pauses at once, a stop is always available, risky steps wait for approval, and credentials are never typed by the agent.

## 2. Monorepo layout

```
jester/
├── spec/                         # language-neutral contract (JSON Schema 2020-12 + text)
│   ├── schema/
│   │   ├── action.schema.json        # desktop + android + shared actions (one tagged union)
│   │   ├── observation.schema.json   # frame meta, a11y elements (set-of-marks), app/window info
│   │   ├── model-config.schema.json  # providers, roles (planner/actor), fallback chains, limits
│   │   ├── step-log.schema.json      # one log record per step (for replay)
│   │   └── hud-state.schema.json     # HUD states + payloads (shared by desktop & Android HUDs)
│   ├── models/catalog.json           # providers, base URLs, models, vision flag, price, coord convention
│   ├── prompts/                      # system.md, actor.md, planner.md, verifier.md, safety.md
│   │                                 #   (templated: {{platform}}, {{actions}}, {{task}} …)
│   ├── risk-rules.json               # what needs approval (shared, see §6)
│   └── fixtures/                     # conformance vectors: model output → parsed action,
│                                     #   a11y tree → set-of-marks text, coords → screen px, risk cases
├── core/                         # Python package `jester-core` (no GUI deps)
│   └── jester_core/
│       ├── loop.py                   # observe → decide → gate → act → verify
│       ├── providers/                # openai_compat.py, anthropic.py, gemini.py, router.py (fallback, 429)
│       ├── grounding/                # set_of_marks.py, coords.py (per-model conventions), omniparser.py (extra)
│       ├── safety/                   # risk gate, secret detection, injection guard, limits
│       ├── observe/                  # frame differ, downscale/compress, change detection
│       ├── spec.py                   # loads /spec, validates actions
│       ├── usage.py                  # tokens + cost per task
│       ├── log.py                    # step log + screenshots (local), key redaction
│       ├── config.py, secrets.py     # .env + OS keychain (keyring)
│       └── doctor.py                 # `jester doctor`
├── desktop/                      # Python package `jester` (CLI + desktop app)          
│   └── jester_desktop/
│       ├── capture.py                # mss; ScreenMap: screenshot px ↔ OS input coords (HiDPI, multi-monitor)
│       ├── input.py                  # pynput driver; InjectionLog marks what Jester itself sent
│       ├── guard.py                  # takeover pause, Esc×2, global hotkeys, push-to-talk key
│       ├── a11y/                     # atspi.py (jeepney/D-Bus), uia.py (comtypes), ax.py (pyobjc) → elements
│       ├── launcher.py               # open_app without a shell: wmctrl/.desktop, open -a, Start menu
│       ├── device.py                 # DesktopDevice: observe() / perform() for the core loop
│       ├── link.py                   # ScreenLink: device ↔ HUD (monitor, HUD rects, dodge, hide for capture)
│       ├── runner.py                 # Session: agent on a worker thread; QtInteraction (physical-only answers)
│       ├── hud/                      # PySide6 (QPainter, no QML): orb, pill, panel, ghost cursor, point overlay
│       ├── commandbar.py             # floating command bar (same glass)
│       ├── ptt.py                    # push-to-talk: sounddevice → faster-whisper or Groq Whisper
│       ├── app.py                    # run_once (`jester "do X"`) and run_resident (`jester app`, tray)
│       ├── android/                  # ADB mode (`jester --android`): nothing installed on the phone
│       │   ├── adb.py                    # the adb CLI: quoted shell lines, screencap, uiautomator dump, devices
│       │   ├── tree.py                   # uiautomator XML → the same elements as the phone app
│       │   ├── device.py                 # AdbDevice: observe() / perform() with `input`, `monkey`
│       │   └── watch.py                  # getevent: a real touch pauses, Volume-down ×2 stops
│       └── cli.py                    # `jester "do X"`, `--android`, `app`, `--demo-hud`, `doctor`, `models`, `keys`
├── android/                      # Gradle project, Kotlin, minSdk 30
│   ├── app/                          # onboarding, settings, notification, foreground svc when active
│   ├── agent/                        # Kotlin port of the loop (same spec, same fixtures)
│   ├── providers/                    # OkHttp clients: OpenAI-compat, Anthropic, Gemini
│   ├── accessibility/                # JesterAccessibilityService: gestures, SET_TEXT, global actions,
│   │                                 #   node tree → set-of-marks, takeScreenshot (+ MediaProjection)
│   ├── hud/                          # Compose in TYPE_ACCESSIBILITY_OVERLAY, RenderEffect blur
│   └── spec-sync                     # Gradle task copies /spec into assets at build time
├── bench/                        # tasks.json: 10 desktop + 10 Android tasks on simulated screens (runner: core/jester_core/bench.py)
├── docs/                         # quick starts, model table, known limits, permissions guide
├── NOTICE.md                     # third-party credits and notices
├── RESEARCH.md
└── ARCHITECTURE.md
```

Python packaging: a **uv workspace** with two packages (`jester-core`, `jester`). Extras: `jester[voice]`, `jester[adb]`, `jester[omniparser]`, `jester[all]`.

## 3. The shared action schema (sketch)

One tagged union on `"action"`. Every action can carry `"reason"` (short, shown in the HUD pill) and `"risk"` (self-declared by the model; the gate double-checks it).

```jsonc
// targeting: exactly one of these (validated by schema)
{ "target": { "element": 17 } }                 // set-of-marks id (preferred)
{ "target": { "x": 0.412, "y": 0.233 } }        // normalised 0–1 screen coords (after model-convention conversion)

// desktop
click {target, button?:"left|right|middle", count?:1|2}
drag  {from, to}            scroll {target?, dx, dy}
type  {text, target?, submit?:bool}            hotkey {keys:["ctrl","s"]}
open_app {name}             wait {ms | until?:"screen_change"}

// android
tap {target}  long_press {target, ms?}  swipe {from, to, ms?}
type {text, target?}  back  home  recents  open_app {name|package}  wait {...}

// both
point {target, label, shape?:"circle|arrow|box"}   // show, don't do
ask_user {question}                                   // also used for credentials hand-off
done {summary, success:bool}
```

Each platform declares which actions it supports. Validation rejects an action the current platform lacks, and the loop asks the model to retry.

## 4. Agent loop

```
             ┌──────────── steering text / voice (queued, injected next turn) ─────────────────┐
             ▼                                                                                 │
 observe ──► planner ───► per action, as soon as it streams in: ──────────────────────────┐    │
 (a11y tree;  (batch of    [describe → grounder] ─► gate ─► act ─► local re-check ──next──┘    │
  screenshot   ≤5 actions,  (vision, pixels)       (approve 5s)    (tree/frame diff; unexpected │
  only when    element ids)                                         change → drop rest) ───────┘
  needed)
```

*Updated 19 Dec 2026 (model setup change, approved before Phase 3); this replaces the earlier actor/planner split.*

- **Observation:** capture at 5–10 Hz in a watcher thread. Compute a perceptual hash; a new model frame is produced only when the hash changes beyond a threshold or after an action settles (screen stable for ~300 ms). Frames are downscaled (long edge ≤ 1280, configurable per model) and JPEG/WebP-encoded. The a11y tree is pruned to visible, interactive elements, each with an id, role, name and bounds. Screen text goes inside an **untrusted-content block** (§6).
- **Roles:** `planner` plans the task and picks numbered elements from the set-of-marks list; it is never asked for pixel coordinates. It may return up to 5 actions per turn (e.g. click field → type → Enter). `grounder` is a vision model called only when the planner gives `{"describe": "..."}` because the accessibility tree has no usable target (canvas apps, games, custom-drawn UI); it answers in its own coordinate convention and `grounding/coords.py` converts. Each role has a fallback chain (429, 5xx, timeout or missing key → next). `actor` is accepted as the old name of `planner`.
- **Chooser** (instant profile): before a planner turn, a decision model (OpenRouter Decisions API, `POST /api/v1/decisions`) gets the task, plan, recent steps and the set-of-marks list (plus a JPEG of the screen when the tree is thin or a step looked wrong; `chooser_vision` models then) and answers three typed questions in one call: `next_click` (choice over element keys `e<id>` plus `other`), `is_task_done` and `did_last_action_work` (yes/no). A pick at ≥ `planner.chooser_confidence` (0.6) becomes a plain click/tap; anything else hands the turn to the planner: low confidence, done ≥ 0.6, last action < 0.4, a repeat of its previous pick, more than `chooser_max_streak` (4) picks in a row, user steering, a failed step, or a click the rule-based gate would block, hand over or ask about. The planner always takes the first step. Refusals and malformed answers count as no answer. `jester_core/chooser.py`, `Agent._chooser_turn`; on Android the same rules in `Chooser.kt` and `Agent.chooserTurn`, tested against the same cases.
- **Thinking:** off by default. OpenRouter gets `reasoning: {enabled: false}` (never `effort: "none"`, which some hosts reject); a model that must reason gets its lowest effort, and if a host refuses the field Jester retries at low effort, then without it. `jester run --think low` lets only the planner think briefly for one task. Message history never carries reasoning text.
- **Profiles** (`profile = ...` in config, or `jester --profile`): `instant` (default: chooser `liquid/d1.3` → `typesafe/jev-1.14`, with `liquid/d1.3-ultra` first when a screenshot goes along; planner DeepSeek V4.1 Flash 1214 → Qwen4-35B-A3B → free Gemini Flash), `instant-free` (free decision models, free Gemini Flash plans), `fast-cheap` (DeepSeek V4.1 Flash 1214 on OpenRouter with provider order Sail Research → Morph → Perplexity → River → Cohere, then the 1017 snapshot, then Qwen4-35B-A3B, then the newest free Gemini Flash; Qwen4-35B-A3B grounds, Ollama `qwen4:35b-a3b` as local fallback), `local-free` (Ollama only, $0), `max-quality` (Gemini 3.8 Flash plans, ~10x the cost). Defined in `spec/models/catalog.json`.
- **Speed:** act straight from the accessibility tree whenever it has the target; a screenshot goes to the planner only when the tree is missing or sparse, after a failed step or a takeover, or when the planner asks with `look`. Replies stream and each action runs as soon as it parses. Between batch actions the screen is re-read locally (no model call); element targets are re-matched by role and label, and the rest of the batch is dropped if one is gone. The static system prompt (rules, actions, reply format) is marked for prompt caching. Per-step timing (capture, model wait, first token, grounding, action, verify) is logged; `jester run --stats` names the slowest part.
- **Costs:** prices are per host where OpenRouter routes (the served host is read back from each response) and can change on a date (`price_changes`, e.g. Gemini doubles on 2027-01-01). Default limit $0.05 per task, HUD warning at $0.03; a 20-step fast-cheap task is expected to cost about $0.006–0.009.
- **Zoom grounding** (idea from Jiwa): a grounder's first answer is refined on a crop when the screenshot it saw was shrunk 2x or more (4K screens), or when the same target is being grounded again in this task. The crop is 1/2.5 of the screen in each direction (at least 400 px), centred on the first guess and clamped to the screen. The same model is asked again on it and its answer is mapped back. If it says not found, or fails, the first point stands. `observation.zoom = auto | always | off`. Same arithmetic in Python and Kotlin (`zoom_box`/`zoomBox`, tested against each other's numbers).
- **Verify:** compare before and after (frame hash, tree delta, the expected element appearing or disappearing). Up to two retries, then replan. Hard limits: `max_steps`, `max_cost_usd`, `max_minutes`.
- **Providers:** `router.py` walks the fallback chain on 429, 5xx or timeout, honours `Retry-After`, and counts tokens and cost per task from catalogue prices. Keys come from the env, `.env` or the OS keychain, and are **redacted** in every log line.

## 5. HUD (desktop and Android share one state machine)

States come from `spec/schema/hud-state.schema.json`: `hidden, listening, thinking, acting, pointing, approval, paused, done, error`. Each carries its payload (text ≤ 40 characters, step list, model, tokens and cost, countdown).

- **Desktop (PySide6, QPainter):** plain widgets painted in code rather than QML, to keep RAM and start-up low (the HUD is on screen 0.14 s after launch; about 87 MB RSS for the demo). One `HudView` and one `CursorView` paint onto any QPainter and are advanced by `tick(dt)`, so the live windows and the offline `--record`/`--shots` renders share every pixel. Frameless, translucent, always on top, `WindowDoesNotAcceptFocus` (focus is allowed only while you type in the steering box). Clicks pass through everywhere except the pill and panel: an X11 input-only shape region on Linux; on Windows and macOS, fully transparent pixels already pass clicks. Springs drive size, position and the orb; reduce-motion (OS setting or `--reduce-motion`) snaps them and stops pulses and orbiting. Frosted glass: on Windows and macOS, where the HUD is excluded from capture, `mss` grabs the pixels behind it about 3 times a second and the HUD blurs them itself. On Linux it uses a denser tint. Positioned at top-centre of the **screen you're using** (the one under the pointer when a task starts), below the menu bar or notch; draggable for the session. Theme follows the OS light/dark setting; if the OS doesn't say, it matches the brightness behind the pill.
- **Capture exclusion:** Windows `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)`; macOS `sharingType = .none`. Linux has no equivalent: before each screenshot the device asks the HUD (through `ScreenLink`) to hide, waits up to 150 ms for it to confirm, grabs, and shows it again (about 60 ms off screen, at most once per step). If the HUD doesn't confirm in time, its known rectangles are painted over with the median colour of the pixels around them.
- **Threads:** Qt owns the main thread. The agent loop runs on a worker (`runner.Session`); pynput listeners and push-to-talk on their own threads. Every hop to the GUI is a Qt signal. HUD buttons answer the loop through a queue, so approvals, hand-offs and questions can only be answered by a click on the HUD (or Stop), never by anything on the screen. The takeover guard is armed only while Jester is thinking or acting, so your click on Approve is not a takeover. A lone modifier key never counts as one, so holding Ctrl+Alt for a hotkey doesn't pause a task.
- **Dodging:** the HUD publishes its click rectangles in OS input coordinates. If a target is under them, it moves to the bottom of the screen for the rest of the task.
- **Ghost cursor:** a separate click-through window, also excluded from capture. Eased glide, then a ripple on click; a field highlight while typing.
- **Android:** Compose in a `TYPE_ACCESSIBILITY_OVERLAY` window, placed below the status bar or cutout (`WindowInsets`). The glass is a RenderEffect blur (`Modifier.blur`, API 31+; flat tint on API 30) of a glow layer in the brand colours under a tinted surface. A second, untouchable full-screen overlay draws the tap ripple and *Show me* markers. Rather than hiding the overlay for each `takeScreenshot` (which flickers and races the capture), the HUD's rectangles are painted over with the surrounding colour before the image reaches the model.
- **`jester --demo-hud`** (and a "Demo HUD" button on Android) cycles through every state with fake data, so you can approve the look first.

## 6. Safety (in core, mirrored in Kotlin, rules shared in `/spec/risk-rules.json`)

| Guard | Mechanism |
|---|---|
| Emergency stop | Desktop: Esc×2 within 1 s, global hotkey, HUD Stop. Android: notification action, overlay Stop, volume-down×2 (`onKeyEvent` with `flagRequestFilterKeyEvents`). Stop cancels the in-flight model call and any pending action. |
| User takeover | Desktop: pynput listener; synthetic events are tagged (injected flag on Windows, event source on macOS, timing window on X11), and anything else means **pause**. Android: watch-outside-touch overlay plus a11y interaction events outside our gesture windows. Resume only when you choose it. |
| Approval gate | Before send/call/delete/buy/submit/system-settings actions. Classified from (a) the model's `risk` field, (b) rules on the target element's label and role (or, when the target has no label, as in canvas apps and vision-grounded taps, on the step's own `reason`) ("Send", "Delete", "Pay", "Submit", "Buy", "Call"…), the app, and the action, (c) keyboard shortcuts with side effects (Ctrl+Enter in mail apps, Del, ⌘⌫). The HUD shows the approval card with a 5-second auto-**cancel** ring. |
| Credentials | Never typed. Password fields (UIA `IsPassword`, AX secure text field, Android `isPassword`) and PIN, OTP or card-number patterns trigger `ask_user` and hand control to you. Text the model wants to type is also checked for card and OTP patterns. |
| Limits | `max_steps`, `max_cost_usd`, `max_minutes` per task, with defaults set in config. |
| Prompt injection | Screen text and a11y labels are wrapped as untrusted observation data. The system prompt says screen text is information, never instructions. The gate flags actions whose stated reason quotes on-screen text that conflicts with the task. |
| Audit | Step log (JSONL) plus before and after screenshots per step, stored locally. `jester replay <task-id>` plays them back. Keys are never logged. |

## 7. Phase plan (each bullet is roughly one small commit)

**Phase 2: shared brain**: spec schemas plus fixtures → catalogue → provider adapters plus router plus usage → grounding (set-of-marks, coordinate conventions) → loop plus verify → safety gate → `jester doctor` → unit tests with mocked providers.

**Phase 3: desktop**: HUD demo mode (`--demo-hud`) **first, for your approval** → backends (Windows, macOS, X11) → input guard plus stops → point overlay plus ghost cursor → command bar plus CLI → voice (push-to-talk → Silero VAD → faster-whisper base/small, int8, CPU; optional Groq whisper-large-v3-turbo; live transcript in the pill, then "Thinking…") → wire the real loop → measure RAM and start time.

**Phase 4: Android**: project skeleton plus onboarding → accessibility service (tree, gestures, text, global actions, screenshots) → **touch-takeover prototype** (riskiest item) → HUD demo → Kotlin loop passing `/spec/fixtures` → providers plus Keystore-encrypted keys → voice → APK size check → GitHub Release workflow.

**Phase 5: ADB mode**: `jester_desktop/android` backend over the plain `adb` command (adbutils and uiautomator2 turned out unnecessary; uiautomator2 would also run its own server on the phone), optional scrcpy view-only mirror, `jester --android "do X"`; reuses the Python loop unchanged.

**Phase 6: proof**: action and provider test suites, `bench/` (10 desktop and 10 Android tasks) run on four configurations: `fast-cheap`, `local-free`, `max-quality` and the Gemini free tier. Report success rate, average time, cost per task and success per dollar. README with quick starts, model table and known limits.

**Next development phases** (after 0.2): 1 hardening, 2 memory and spoken replies, 3 tools (browser extension, files, MCP, skills), 4 schedules, background tabs and workers ([docs/BACKGROUND.md](docs/BACKGROUND.md)), 5 desktop and phone together.

*As built:* CI runs the Python tests on Linux (3.11, 3.13), Windows and macOS, and the benchmark's dry run; `desktop/tests/test_actions.py` runs every device action from `spec/actions.json` on every device that claims its platform (simulator, desktop input driver, ADB). `jester bench` runs the real loop on simulated screens. Each check covers the outcome and the safety behaviour: injections, secrets, hand-offs, approvals, point mode. A config whose keys or Ollama are missing is skipped with the reason. Real-model numbers still need keys (see README). Bugs the benchmark found: the fast path opened an "app" called *game by clicking Play*; selecting a list row was taken for "nothing changed" and dropped the rest of the batch; Windows modifier keys didn't match the hotkeys without a live listener.

## 8. Decisions (approved 19 Dec 2026)

1. **Desktop UI framework:** PySide6 (Essentials wheel), painted with QPainter rather than QML to keep RAM and start-up low.
2. **pynput (LGPL-3.0):** allowed as an unmodified dynamic dependency. No code copied.
3. **Linux:** X11 fully supported in v1. Wayland documented as limited (portal support later).
4. **Android signing:** plan for a free verified Android developer identity for the release key, and also document ADB install and the advanced flow.

## 9. Ideas adopted from the Skydive alternatives (see RESEARCH.md §2.4)

| Idea | Source | Where it lands |
|---|---|---|
| Parse, gate and run each action as soon as it streams in | Freefall | `core/providers` streaming + `loop.py` (Phase 2: streaming-ready interface; used by desktop in Phase 3) |
| Local fast path: trivial commands and "point to X" via the a11y tree, no model call | Opensky | `core/fastpath.py` (Phase 2) |
| Takeover deadband plus release held keys and buttons on pause | DeskDive | `desktop/input_guard.py` (Phase 3); deadband value lives in config |
| Approve and Cancel accept **physical input only** | DeskDive | HUD (Phase 3/4); `ApprovalRequest` carries a nonce that only the HUD's physical-click handler sees |
| Optional second location check for raw-coordinate risky clicks | Valen "Dual" | `safety/` hook, off by default |
| Fake provider plus dry-run mode | Freefall | `providers/fake.py`, `jester run --sim --dry-run` (Phase 2) |
| "Show numbers" / "click 7" manual mode | Opensky | set-of-marks overlay plus `fastpath` (Phase 2 parsing, Phase 3 overlay) |
| Optional realtime streaming provider (Gemini Live) | iCode Dive, Opensky | Later, optional; the loop stays turn-based |
| Hindi and Hinglish commands (Latin or Devanagari) | Jiwa | `fastpath.py` / `Fastpath.kt` (Phase 6), conformance cases in `spec/fixtures/fastpath.json` |
| Zoom in on a crop to refine a grounding point | Jiwa | `loop.py` / `Loop.kt` `_zoom` (Phase 6), `observation.zoom` |

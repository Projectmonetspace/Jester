# Settings map

Every constant, default, threshold, prompt, hotkey, colour and timing found in the code on 22 December 2026, with a
proposal for each: should you be able to change it, on which page, and if not, why not.

**Built since** (23 December 2026): the pages of sections 3 to 9, on the computer and the phone, from `spec/settings.json`.
That file is what counts now; this map stays for the reasons. Not built: Sarvam and translation, per-job settings beyond
those on Models, the phone's shortcuts (it has none).

**How to read it**

- **Edit?** `Yes` = shown on its page. `Adv` = shown under the collapsed *Advanced options* of that page.
  `No` = stays in the code, with the reason. `Locked` = a safety rule nobody can turn off, including me.
- **Now** says where it can be changed today: `config` (desktop `config.toml`), `app` (a screen has it), `–` (nowhere).
- Files: `config.py`, `loop.py`, `voice.py`… are in `core/jester_core/`; names with `D/` are in
  `desktop/jester_desktop/`; names with `A/` are in `android/app/src/main/kotlin/dev/jester/app/`; `K/` is the shared
  Android core `android/agent/src/main/kotlin/dev/jester/agent/`.
- **Phone** column: ✓ = the phone already reads it, `+` = the phone uses a fixed value and gets the setting, `–` = it doesn't apply.

## Decisions I need from you

1. **Three settings do nothing today:** `safety.approval_default` (it can only be "cancel"), `safety.dual_check_coordinates`
   and `voice.hotkey`. I suggest leaving them out of Settings. An old config file that has them still loads.
2. **The approval countdown can be as short as 1 second** in the config file. I suggest a floor of 3 seconds on the
   computer and 15 on the phone. Running out always means *no*.
3. **Prompts.** I suggest you can add your own instructions (Behaviour) and edit the planner prompt (Advanced), while the
   safety paragraphs are added after your text and can't be removed.
4. **Colours.** The rebrand makes the look monochrome with one theme file. I suggest no colour picker: only text size, opacity,
   position, orb style and motion can be changed.
5. **Light theme.** The brand is dark only. I suggest dropping light mode, so `desktop.theme` disappears. Say so if you want to keep it.
6. **`local_model`, `compute_type`, `device`** (Whisper on the computer) stay in Advanced. Most people never need them.

---

## 1. Models

| Setting | Current value | Where it lives | Allowed range | Edit? | Now | Phone |
|---|---|---|---|---|---|---|
| Preset | Instant | `config.py` `DEFAULT_PROFILE`; presets in `spec/models/catalog.json` | Instant, Fast-cheap, Instant free, Max quality, Local free, your own mixes | Yes | app | ✓ |
| Clicker and its fallbacks | the preset's decision models | `roles.chooser`, `roles.chooser_vision` | 0–5 decision or chat models; none = planner clicks | Yes | app | + |
| Planner and its fallbacks | the preset's chat models | `roles.planner` | 1–5 chat models | Yes | app | ✓ |
| Pixel finder and its fallbacks | the preset's vision models | `roles.grounder` | 0–5 vision models with a known position format | Yes | app | ✓ (list) |
| Voice (speech to text) and its fallbacks | cloud speech model from your key | `roles.stt`, else `voice.py` `OPENROUTER_VOICE`, `DEFAULT_MODELS` | 1–5 speech models, cloud or local | Yes | app | + |
| Spoken replies (text to speech) | system voice | `roles.tts` | system voice, 1–5 speech models, or Off | Yes | app | + |
| Translation | Off | not built | Off, or a provider that supports it | Yes, with Sarvam | – | + |
| Thinking, per job | Off | `slots.*.thinking`, `planner.reasoning_effort` | off, low, high, model's own | Yes | app | + |
| Temperature, per job | 0.2 (speed tests, message routing and speech: 0) | `router.py` `TEMPERATURE`; `conductor.py:98` | 0–2 | Adv | app (planner) | + |
| Longest reply, per job | planner 900 tokens (3,000 with tools), pixel finder 200, other 600 | `loop.py:764`, `:1247`, `:1299`; `router.py`; `K/Loop.kt:498,501,839,882` | 16–32,000 | Adv | app (planner) | + |
| OpenRouter host | Jester's order per model (`routing` in the catalogue) | `slots.*.host`; `spec/models/catalog.json` | Jester's choice, cheapest, first to answer, fastest, or a named host | Yes | app | + |
| Confidence threshold of the clicker | 0.6 | `loop.py:377` `planner.chooser_confidence` | 0–1 | Yes | app | + |
| Clicker picks in a row before the planner looks | 4 | `loop.py:378` `planner.chooser_max_streak` | 1–20 | Adv | config | + |
| Elements offered to the clicker | 40 | `chooser.py` `MAX_OPTIONS`; `K/Chooser.kt` | – | No: decision models get worse with longer lists | – | – |
| Past steps the clicker sees | 6 | `chooser.py` `HISTORY` | – | No: tuned with the question it is asked | – | – |
| Models per fallback list | 5 | `slots.py` `MAX_CHAIN` | – | No: a longer list only makes a failure slower | – | – |
| Frontier tab cutoff | top 30 of the intelligence ranking | `picker.frontier_top` | 1–500 | Adv | config | – |
| Share meant by Smartest / Fastest / Cheapest | best 25% | `catalogue.py` `BEST_SHARE` | 5–50% | Adv | – | – |
| "New" means | 30 days | `catalogue.py` `NEW_S` | 7–90 days | Adv | – | – |
| How long the model list is kept | 24 hours | `catalogue.py` `CACHE_S` | – | No: *Refresh list* does it on demand | – | – |
| How long thinking details are kept | 3 days | `reasoning.py` `CACHE_S` | – | No: internal cache | – | – |
| Your additions to Uncensored | none | `picker.uncensored` | Ollama or Hugging Face names | Yes | app | – |
| Uncensored seed list and auto-detect words | 3 models; "uncensored", "abliterated" | `spec/models/uncensored.json` | – | No: shipped data, open to edits in the repo; yours go in the row above | – | – |
| Top pick rules (task size 20 steps × 3,000 in + 200 out, 64K context) | as listed | `spec/models/catalog.json` `openrouter_picks` | – | No: costs must be comparable between models | – | – |
| Speed test | 5 models, 1 request, 16 tokens, kept 7 days | `speedtest.py`; `K/Picks.kt`; `A/Prefs.kt` | – | No: your own rule on spending | – | – |

## 2. Providers

| Setting | Current value | Where it lives | Allowed range | Edit? | Now | Phone |
|---|---|---|---|---|---|---|
| Key per provider | yours | OS keychain, service `jester`; Android Keystore (`A/Keys.kt`) | any | Yes | app | ✓ |
| Custom OpenAI-compatible provider | none | `providers.<name>` | name, https address (http only on this computer), key | Yes | app | + |
| Ollama address | `http://localhost:11434/v1` | `spec/models/catalog.json`; `A/Prefs.kt` `localServer` | an address | Yes | config | ✓ |
| Gemini free-tier key counts as $0 | off | `providers.gemini.billing` | on, off | Yes | config | + |
| Key prefixes used to suggest a provider | `sk-or-`, `sk-ant-`, `AIza`, `gsk_` and a few more | `onboard.py` `KEY_PREFIXES`; `K/Slots.kt` | – | No: only a hint, and you confirm it | – | – |
| Provider addresses | official ones | `spec/models/catalog.json` | – | No: a changed address could send your key to someone else. Use a custom provider | config | – |

## 3. Voice

| Setting | Current value | Where it lives | Allowed range | Edit? | Now | Phone |
|---|---|---|---|---|---|---|
| Hands-free | off (0.6.2 and earlier: on, kept when upgrading) | `voice.hands_free`; `A/Prefs.kt` `handsFree` | on, off | Yes | app | ✓ |
| Wake word | "jester" | `voice.wake_word` | a word, or none | Yes | config | ✓ (on/off) |
| I also speak Hindi | off | `voice.hindi`; `A/Prefs.kt` `hindi` | on, off (a 44 MB download) | Yes | app | ✓ |
| Who listens on the phone | the phone's recogniser when it has one; else none, and hands-free stays off | `A/Prefs.kt` `handsFreeEngine`, `cloudYes`, `voiceEngine` | phone, jester (own detector, a download), cloud (asks for a yes per provider) | Yes; one setting instead of today's two | app | ✓ |
| Silence that ends a sentence | 0.7 s | `voice.pause_s`; `A/ListenService.kt` `PAUSE_S` | 0.3–3 s | Yes | config | + |
| Listens without the wake word after a reply | 20 s | `voice.follow_s`; `A/ListenService.kt` `FOLLOW_S` | 0–120 s | Yes | config | + |
| Listens without the wake word after a task | 30 s | `voice.ready_listen_s`; `A/TaskRunner.kt` `READY_MS` | 0–3,600 s | Yes | config | + |
| Language | detected | `voice.language` | detected, or one language | Yes | config | + |
| Send as soon as you stop talking | on | `voice.auto_send` | on, off | Yes | config | + |
| Read replies aloud | while hands-free is on | `voice.speak` | automatic, always, never | Yes | config | ✓ |
| Speaking speed | 0 | `voice.speak_rate` | −10 to 10 | Yes | config | + |
| System voice | the system's | `voice.speak_voice` | installed voices | Yes | config | + |
| Microphone | system default | `D/listen.py`, `D/ptt.py` (no setting) | your microphones | Yes | – | – |
| Speaker | system default | `D/speak.py` (no setting) | your speakers | Yes | – | – |
| Older engine choice | auto | `voice.engine`, `voice.cloud_model` | auto, local, OpenRouter, Gemini, Groq | No: replaced by the Voice job on Models; old files keep working | config | – |
| Whisper on this computer: size, precision, device | base, int8, CPU | `voice.local_model`, `compute_type`, `device` | tiny/base/small; int8/float16/float32; CPU/CUDA/auto | Adv | config | – |
| Speech detection for local Whisper | Silero | `voice.vad` | Silero, none | Adv | config | – |
| Longest push-to-talk recording | 30 s (tap: under 0.35 s ignored) | `D/ptt.py` `MAX_SECONDS`, `MIN_SECONDS`; `A/Voice.kt` | 10–120 s | Adv | – | + |
| Longest hands-free sentence | 15 s | `D/listen.py` `max_s` | 5–30 s | Adv | – | + |
| Loudness that counts as speech | floor 260, trim 150, silent 60 | `D/listen.py`; `voice.py` `SPEECH_FLOOR_RMS`, `SILENT_RMS` | low, normal, high | Adv: one "microphone sensitivity" choice | – | + |
| Longest reply read aloud | 300 characters | `spec/speech.json` | 100–1,000 | Adv | – | + |
| Echo filter (how it ignores its own voice) | 60% same words, 2.5 s | `spec/speech.json` | – | No: wrong values make Jester talk to itself | – | – |
| Stop words ("stop", "ruko", "रुको"…) | list | `voice.py` `_HALT`; `K/Listen.kt` | – | Locked: part of the emergency stop. Extra words could be added, none removed | – | – |
| Words that sound like "Jester" | list | `voice.py` `_WAKE_SOUNDALIKES`; `K/Listen.kt` | – | No: only fits the default word | – | – |
| Transcription prompt | see code | `voice.py` `TRANSCRIBE_PROMPT`; `K/Listen.kt` `PROMPT` | – | No: small changes made models invent commands | – | – |
| Sarvam mode, key terms, voice, pace, pitch, loudness, temperature | – | not built | see your spec | Yes, with Sarvam | – | + |

## 4. Behaviour

| Setting | Current value | Where it lives | Allowed range | Edit? | Now | Phone |
|---|---|---|---|---|---|---|
| Do it, or show me | do it | `mode`; `A/Prefs.kt` `showMode` | act, point | Yes | config, app | ✓ |
| Actions per turn | 5 | `planner.max_batch` | 1–10 | Yes | config | + |
| Steps per task | 40 | `limits.max_steps` | 1–500 | Yes | config | ✓ |
| Minutes per task | 15 | `limits.max_minutes` | 0.1 and up | Yes | config | + |
| Cost per task | $0.05 | `limits.max_cost_usd` | 0 and up | Yes | config | ✓ |
| Cost warning | $0.03 (phone: 60% of the limit) | `limits.cost_warn_usd`; `A/Prefs.kt` | 0 and up | Yes | config | + |
| Cost per day | $1.00 | `limits.max_daily_usd` | 0 (no limit) and up | Yes | config | ✓ |
| Failures in a row before giving up | 4 | `limits.max_consecutive_failures` | 1–20 | Yes | config | + |
| Assumed price of an unknown model | $5 in, $15 out per million | `limits.unknown_price_per_m` | 0 and up | Adv | config | + |
| Custom instructions | none | not built | up to 2,000 characters | Yes | – | + |
| Rules per app | none | not built | instructions, act/point or blocked, per app | Yes | – | + |
| Blocked apps | none | `safety.blocked_apps` | app or window names | Yes | config | + |
| Mouse while you work | share it | `desktop.pointer` | share, stay, strict | Yes | config | – |
| Your movement that counts as taking over | 8 px | `desktop.takeover_deadband_px` | 0–100 px | Adv | config | – |
| Wait until your hands are still / give up waiting | 0.5 s / 20 s | `D/device.py` `USER_IDLE_S`, `WAIT_FOR_YOU_S` | 0.2–5 s / 5–120 s | Adv | – | – |
| Ready for the next task after one ends | on | `desktop.stay_open` | on, off | Yes | config | – |
| Screen to work on | the one with your pointer | `desktop.monitor` | active, 1, 2, … | Yes | config | – |
| Check typed text | on | `desktop.verify_typing` | on, off | Adv | config | – |
| Pause after each action before looking | 0.5 s | `loop.py` `settle_s`; `D/cli.py:373` | 0.1–3 s | Adv: raise it on a slow computer | – | + |
| Queued tasks | 20 | `D/runner.py` `MAX_QUEUE` | – | No: a guard against runaway voice input | – | – |
| Remember facts | on | `memory.enabled` | on, off | Yes | config | ✓ |
| Memory size | 200 facts, 8 per task | `spec/memory.json` | – | No: more facts cost tokens on every step | – | – |
| Skills | on | `skills.enabled` | on, off | Yes | config | + |
| Schedules / warning before a scheduled task | on / 10 s | `schedules.enabled`, `countdown_s`; `A/Scheduled.kt` `COUNTDOWN_S` | on, off / 3–300 s | Yes | config | + |
| What "morning", "evening" mean | 9:00, 14:00, 18:00, 21:00 | `spec/schedule.json` `parts` | a time each | Yes | – | + |
| Missed schedules, retries | 6 hours; after 5 and 15 min; off after 5 failures | `spec/schedule.json` | – | No: keeps a broken schedule from spending money | – | – |
| Folders Jester may use | none | `files.folders` | your folders | Yes | app | – |
| Tools (files, MCP, browser) | on | `tools.enabled`, `browser.enabled` | on, off | Yes | config | – |
| Phone and computer link: on, share memory, notify | on | `devices.*` | on, off | Yes | app | ✓ |
| Other computers (workers) | none | `workers.*` | name and command | Adv | config | – |

## 5. Appearance

| Setting | Current value | Where it lives | Allowed range | Edit? | Now | Phone |
|---|---|---|---|---|---|---|
| Theme | follow the system | `desktop.theme`; `A/Theme.kt` | auto, light, dark | Decision 5 | config | system |
| Pill position | top centre; dragging lasts until you close Jester | `D/hud/window.py` `TOP_GAP`, `_user_offset`; `A/Overlay.kt:62` | top/bottom × left/centre/right, or where you drag it, remembered | Yes | – | + |
| Pill size | 40 px high, 210–500 wide, panel 392 | `D/hud/view.py` | 80–200% | Yes | – | + |
| Pill opacity | dark 168, light 176 of 255 (phone 200, 214) | `D/hud/theme.py`; `A/Theme.kt` | 60–100% | Yes | – | + |
| Orb style | juggling balls, 46 px | `D/hud/view.py` `ORB_D`; `A/HudUi.kt` | orb, ring, dot | Yes | – | + |
| Text size | 100% (list and windows: 13–15 px) | `D/setup_window.py`, `D/tools_window.py`, `D/commandbar.py`, `D/hud/view.py` | 90–200% | Yes | – | system |
| Ghost cursor and marks | on | `D/hud/cursor.py`; `A/HudUi.kt` | on, off | Yes | – | + |
| Animation speed | 100% (ripple 0.55 s, pulse 0.7 s, ring 1.1 s) | `D/hud/cursor.py` `RIPPLE_S`; `A/HudUi.kt:154,185,200` | 50–200% | Yes | – | + |
| Reduce motion | follow the system | `desktop.reduce_motion`, `JESTER_REDUCE_MOTION` | auto, on, off | Yes | config | system |
| "Done" stays on screen | 3 s, then ready after 1.6 s (phone 1.6 s) | `loop.py:384`; `D/runner.py` `READY_AFTER_S`; `A/TaskRunner.kt` | 1–15 s | Yes | – | + |
| Short messages stay | 2.6 s | `D/runner.py` `TOAST_MS` | 1–10 s | Adv | – | + |
| Marks shown at once | 8 | `D/hud/cursor.py` `MAX_MARKS` | – | No: more would cover the screen | – | – |
| Command history | 50 (phone 20) | `D/commandbar.py` `HISTORY_MAX`; `A/Prefs.kt` | 0–200 | Yes, on Privacy | – | + |
| Colours | see section 10 | many files | – | No: one theme file, brand colours | – | – |

## 6. Shortcuts

| Setting | Current value | Where it lives | Allowed range | Edit? | Now | Phone |
|---|---|---|---|---|---|---|
| Command bar | Ctrl+Alt+J | `D/guard.py` `DEFAULT_HOTKEYS`, `desktop.hotkeys` | any free combination | Yes, with conflict check | config | – |
| Hold to talk | Ctrl+Alt+V | same | same | Yes | config | – |
| Show or hide the panel | Ctrl+Alt+H | same | same | Yes | config | – |
| Stop | Ctrl+Alt+X | same | same; can't be empty | Yes, on Safety | config | – |
| Esc twice stops | within 1 s | `D/guard.py` `esc_window_s` | – | Locked: always works, whatever you set above | – | – |
| Volume-down twice stops (phone) | within 1 s | `A/JesterService.kt:74`; `D/android/watch.py` | – | Locked: always works | – | ✓ |
| Keys inside the command bar | Enter, Tab, ↑, Esc | `D/commandbar.py` | – | No: standard keys, needed for keyboard use | – | – |

## 7. Privacy

| Setting | Current value | Where it lives | Allowed range | Edit? | Now | Phone |
|---|---|---|---|---|---|---|
| Send screenshots | only when the element list isn't enough | `observation.send_image` | automatic, when it changes, always, never | Yes | config | ✓ |
| Keep a step log | on | `log.enabled` | on, off | Yes | config | ✓ |
| Save screenshots in the log | off | `log.screenshots` | on, off | Yes | config | – |
| Delete logs after | 7 days | `log.keep_days` | 0 (never) and up | Yes | config | + |
| Log folder | Jester's data folder | `log.dir` | a folder | Adv | config | – |
| Clear history, logs, memory | buttons in several places | `D/commandbar.py`, `D/tools_window.py`, `A/MainActivity.kt` | – | Yes: one place | app | ✓ |
| Which provider gets what | a sentence in the setup window | `D/setup_window.py` | – | Shown, from your live settings | app | + |
| Files deleted by Jester are kept | 30 days | `tools/files.py` `BIN_DAYS` | 1–365 days | Adv | – | – |
| Spending history | 31 days | `budget.py` `KEEP_DAYS` | – | No: needed for the daily limit; amounts only | – | – |
| Hiding keys in logs | always | `secrets.py`; `K/Providers.kt` | – | Locked | – | – |
| Things memory refuses (passwords, card numbers, IDs) | list | `spec/memory.json` | – | Locked | – | – |
| Private files Jester never opens (keys, wallets, app data) | list | `tools/files.py` `SECRET_NAMES`, `PROGRAM_DATA` | – | Locked | – | – |

## 8. Safety

| Setting | Current value | Where it lives | Allowed range | Edit? | Now | Phone |
|---|---|---|---|---|---|---|
| Approval countdown | 5 s (phone: at least 15 s) | `safety.approval_timeout_s`; `A/TaskRunner.kt` `approve` | 3–600 s; phone 15–600 s | Yes (decision 2) | config | + |
| Approval wait for background tasks | 10 min | `safety.background_approval_timeout_s` | 5 s–24 h | Yes | config | + |
| Extra approvals: your own words per kind | none | `safety.extra_risk_words` | words; adds only | Yes | config | + |
| Never do, even with approval | none | `safety.never` | send, call, delete, buy, submit, settings | Yes | config | + |
| Something your request didn't mention | block or ask, per kind | `safety.out_of_scope` | block, ask | Yes | config | + |
| Approve from the paired phone or computer | on | `devices.approve_from_phone`; `A/Prefs.kt` `approveElsewhere` | on, off | Yes | app | ✓ |
| Approval before send, call, delete, buy, submit, settings | always | `spec/risk-rules.json`; `safety/gate.py`; `K/Safety.kt` | – | **Locked** | – | – |
| No answer means no | always | `loop.py`; `A/TaskRunner.kt` | – | **Locked** | – | – |
| Only a click or tap approves, never voice or a model | always | `D/runner.py`; `A/TaskRunner.kt` | – | **Locked** | – | – |
| Passwords, codes, card details are never typed | always | `spec/risk-rules.json` `credential` | – | **Locked** | – | – |
| Text on the screen is never an instruction | always | `spec/prompts/system.md`; `injection_markers` | – | **Locked** | – | – |
| An emergency stop exists | Esc twice; volume-down twice | `D/guard.py`; `A/JesterService.kt` | – | **Locked** | – | – |
| Built-in risk words, risky apps, terminal rules | lists | `spec/risk-rules.json` | – | Locked: you can add, not remove | – | – |
| An approval older than this is checked against the screen again | 8 s | `loop.py` `STALE_APPROVAL_S` | – | Locked | – | – |
| A click too soon after a card appears doesn't count | 0.7 s | `D/background.py` `CLICK_GUARD_S`; `A/Together.kt` `SETTLE_MS` | – | Locked | – | – |

## 9. Advanced

| Setting | Current value | Where it lives | Allowed range | Edit? | Now | Phone |
|---|---|---|---|---|---|---|
| Planner prompt | 638 words | `spec/prompts/system.md`; extra rules in `prompts.py` | text; safety part fixed (decision 3) | Adv | – | + |
| Show-me prompt | 48 words | `spec/prompts/mode_point.md` | text | Adv | – | + |
| Pixel finder, UI-TARS and actor prompts | 12–66 words | `spec/prompts/` | – | No: they define the reply format the code reads | – | – |
| Message-routing prompt | see code | `conductor.py` `PROMPT` | – | No: same reason | – | – |
| Clicker questions | see code | `chooser.py` | – | No: same reason | – | – |
| Image size sent | 1,280 px | `observation.max_edge`; `A/JesterService.kt` `MAX_EDGE` | 320–4,096 px | Adv | config | + |
| Image format and quality | JPEG 70 | `observation.format`, `quality` | JPEG, PNG, WebP; 10–100 | Adv | config | + |
| Zoom in for small targets | automatic (at half size, 2.5×) | `observation.zoom`; `loop.py` `ZOOM_*` | automatic, always, off | Adv | config | + |
| Elements listed to the planner | 150 | `observation.max_elements` | 10–1,000 | Adv | config | + |
| Change that counts as "the screen changed" | 6 | `observation.change_threshold` | 0–64 | Adv | config | + |
| Read the app's buttons (accessibility) | on | `desktop.accessibility` | on, off | Adv | config | – |
| Act while the reply is still arriving | on | `planner.stream` | on, off | Adv | config | + |
| Time to wait for a model | 60 s; clicker 10 s; message routing 6 s; speech 30 s | `providers/base.py`; `loop.py:700`; `conductor.py:90`; `voice.py` | 5–300 s | Adv | – | + |
| Wait after a rate limit | what the provider says, else 30 s | `router.py`; `K/Router.kt` | – | No: the provider decides | – | – |
| Ports | 47831 browser, 47832 phone | `browser.port`, `devices.port` | 1,024–65,535 | Adv | config | – |
| Connection limits: messages, chunks, pings, tries, code validity | see file | `spec/devices.json`; `D/peer.py`; `K/Devices.kt` | – | No: both devices must agree, and some protect the pairing code | – | – |
| Largest file between devices | 2,048 MB | `spec/devices.json` `max_file_mb` | – | No: both devices must agree | – | – |
| Tool limits: 24 tools, 6,000 characters per result, 90 s per call | as listed | `tools/__init__.py`, `tools/mcp.py` | 5–600 s for the call; the rest fixed | Adv (time only) | – | – |
| File limits: 5,500 characters a page, 20 MB a file, 150 per list | as listed | `tools/files.py` | – | No: they keep prompts small and tasks cheap | – | – |
| Background tabs kept open | 3 | `D/background.py` `KEEP_TABS` | 0–10 | Adv | – | – |
| Skill limits: 100 skills, 25 steps | as listed | `spec/skills.json` | – | No: keeps prompts small | – | – |
| Export and import settings | – | not built | a file, never with keys | Yes | – | + |
| Environment switches | `JESTER_HOME`, `JESTER_CONFIG`, `JESTER_PROFILE`, `JESTER_ADB`, `JESTER_REDUCE_MOTION` | `paths.py`, `config.py`, `D/` | – | No: for scripts and support; listed in the docs | – | – |

## 10. Colours, fonts and shapes today

All of these go into one theme file per app in the redesign. None becomes a setting.

| Use | Current value | Where it lives |
|---|---|---|
| Working / thinking / listening, ready / pointing | `#60A5FA` / `#A78BFA` / `#22D3EE` / `#F472B6` | `D/hud/theme.py`, `A/Theme.kt` |
| Needs approval / done / error / paused | `#F59E0B` / `#22C55E` / `#EF4444` / `#94A3B8` | same |
| Three balls (the present mark) | `#22D3EE`, `#F472B6`, `#FBBF24` | `D/hud/theme.py`, `A/Theme.kt`, `packaging/make_icons.py`, Android launcher icons |
| Window background and text | `#12121A`, `#1C1C26`, `#F4F4F6`, `#A3A3B2`, `#6B6B78` | `D/setup_window.py`, `D/tools_window.py`, `D/models_page.py` |
| Purple accents | `#A78BFA`, `#C4B5FD`, `#7C5CF0`, `#8D70F5` | `D/setup_window.py`, `D/models_page.py`, `D/providers_page.py`, `D/tools_window.py` |
| Browser extension | `#FBF9F4`, `#1D1A26`, `#6B3FD4`, `#A585F2` and six more; outline `#FF8800` | `D/extension/popup.css`, `page.js` |
| Android app | primary `#A78BFA` (light `#6D4AE0`), background `#0F0F16` (light `#F7F7FB`) | `A/Theme.kt` |
| Fonts | Inter, then system fonts | `D/hud/theme.py` `FONT_FAMILIES`; Android system font |
| Pill shadow margin, chip and step heights, 60 frames a second | 26, 28, 22 px; 16 ms | `D/hud/view.py`, `D/hud/window.py` |

## 11. Fixed on purpose

Too low-level to be useful as settings, and wrong values break things rather than change them:

- **Input timing:** glide 0.06 s in 6 steps, key gap 12 ms, drag gap 18 ms, how long Jester's own input is recognised
  as its own (0.2–3 s). `D/input.py`, `D/device.py`. A wrong value makes Jester think you took over, or miss that you did.
- **Reading the screen:** 3,000 nodes in 0.8 s, browser page 1.2 s, then a 15 s rest when it doesn't answer.
  `D/a11y/`, `D/page.py`. These keep Jester quick on slow computers.
- **Position formats:** patch size 28, pixel limits, coordinate conventions. `grounding/coords.py`. Set by each model.
- **Screen comparison:** 20 changed pixels count as a change. `observe/frames.py`. Tuned so a blinking cursor doesn't.
- **Cost estimates:** 3.5 characters a token, 1,600 tokens an image. `budget.py`. Deliberately cautious, so limits hold.
- **Spoken commands and app aliases** in English, Hindi and Hinglish. `fastpath.py`, `spec/schedule.json`,
  `spec/skills.json`, `spec/devices.json`. They are language rules; new phrases are welcome in the repo.
- **Protocol names, role tables, retry and polling loops of 0.05–0.5 s, benchmark and demo values.**

## 12. How Settings will be built from this

- **One schema** (`spec/settings.json`): for each setting its key, page, label, one-line explanation, type, range, default,
  *advanced* and *locked* flags, and whether it applies to desktop, phone or both. The desktop window, the Android screens,
  `jester config get / set / reset`, and the check of `config.toml` all read it. A test fails when a setting is missing one of these.
- **Upgrades:** your `config.toml`, keychain keys and phone settings are read as they are. Settings that move keep their
  old name working. A test upgrades a 0.6.1 setup and checks that every key and value survives.
- **Every setting** gets its explanation, a reset, and shows up in the settings search. Advanced ones stay collapsed.
- **Locked rules** are shown on the Safety page with a lock and one line on why, so you can see them. They have no switch, and
  config, import and CLI refuse to change them.

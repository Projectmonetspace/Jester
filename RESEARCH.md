# Jester: Phase 1 research

_Researched 19 December 2026 (§2.4 added the same day after review). Stars, licences, repo sizes and last-push dates come from the GitHub REST API on that day. Architecture notes come from each project's README and docs. Where I relied on general knowledge rather than a source read today, the text says so._

---

## 1. What OpenAI Skydive does (the target to match)

Sources: [openai.com/index/meet-skydive](https://openai.com/index/meet-skydive/) (14 Dec 2026; Windows support added 18 Dec), DataCamp's explainer, Apideck, Computerworld, ZDNet hands-on, daily.dev review round-up.

| # | Skydive feature | How Skydive does it | What Jester will do |
|---|---|---|---|
| 1 | **Continuous screen watching** | Streams a **live video feed** of the whole desktop to one model (GPT‑6.1 Terra) and gets a sense of time passing. It can act *while you are still talking*. | No open or free model takes live desktop video today, so we **approximate** it. A watcher thread captures cheaply at 5–10 Hz, hashes each frame, and only sends a new (downscaled, compressed) frame when the screen changes or an action settles. The model's view is never more than one frame stale, and idle screens cost no tokens. |
| 2 | **Act mode** | Clicks, types and navigates in your apps, with adjustable cursor speed. | `act` actions (click/tap/type/scroll/…) through the shared action schema. A "ghost cursor" glides to the target at a speed you choose. |
| 3 | **Point mode** | Draws on an overlay ("circle where you should click"), shows on-screen text, and can annotate apps. You can restyle the text colours. | A `point` action: the HUD draws a circle, arrow or label on a transparent click-through overlay, the pill shows the instruction, and Jester waits for **Done**. |
| 4 | **Voice input** | Mic audio goes straight into the model as audio tokens. You can switch between voice and text in one session. | Push-to-talk: speech-to-text (faster-whisper locally, or Groq Whisper), then text. We transcribe rather than stream audio tokens, because few free models accept audio. |
| 5 | **Steering mid-task** | Give new instructions by voice or text while it works; it changes course. | A steering text box in the expanded HUD, plus voice. New input is placed in the next model turn as a high-priority user message, and the plan is redone. |
| 6 | **Take over by moving the mouse** | "Skydive will always prioritize user inputs over agent inputs". Moving the mouse takes control. Help Center: some actions may continue, and it may take the pointer back when you stop. | An input monitor tells **synthetic** input from **physical** input. Any physical mouse or keyboard input (or touch on Android) means instant **Pause**. Jester resumes only when you press **Resume**, never on its own. |
| 7 | **Emergency stop** | On-screen Stop button, **Esc twice within 1 s**, or the start shortcut (Control+Space by default on Mac). | Desktop: Esc×2 within 1 s, a global hotkey, and the HUD Stop button. Android: notification Stop, overlay Stop, and volume-down×2. |
| 8 | **Pause before risky actions** | "Ask for your review and pause for a few seconds before taking certain actions, like sending a message or permanently deleting files." A real-time safeguard model can block an action before it runs. | A rule-based risk gate plus a `risk` field the model must declare. Approval is required for sending, calling, deleting, buying, submitting forms and system settings. Credentials are always handed to you. |
| 9 | Privacy | Screen video and audio are never stored. A transcript and action record are kept only if safety checks flag something. | Everything stays local except the model calls you configure. The action log with screenshots is stored **locally only** and can be turned off. |
| 10 | Speed | About 2 min per OSWorld 2.1 task, against 11 min for the old screenshot loop. | Fewer round-trips: accessibility-tree grounding (no vision call needed for many steps), frame diffing, and a split between a fast actor and a slower planner. |

**What Skydive doesn't have, and Jester adds:** open source, any model (including free and local ones), Linux, Android on the phone itself, and driving a phone from the desktop over ADB.

---

## 2. Open-source landscape

### 2.1 Desktop agents and libraries

| Project | Stars | Licence | Last push | Repo size | Status |
|---|---:|---|---|---:|---|
| [bytedance/UI-TARS-desktop](https://github.com/bytedance/UI-TARS-desktop) | 39.6k | Apache-2.0 | 2026-10-09 | 188 MB | **Archived** |
| [simular-ai/Agent-S](https://github.com/simular-ai/Agent-S) | 13.3k | Apache-2.0 | 2026-12-19 | 65 MB | Active (v0.3.3, Nov 2026) |
| [openinterpreter/openinterpreter](https://github.com/openinterpreter/openinterpreter) | 69.1k | Apache-2.0 | 2026-12-14 | 431 MB | Active, but now a **Rust coding agent**: OS mode is gone |
| [OthersideAI/self-operating-computer](https://github.com/OthersideAI/self-operating-computer) | 10.3k | MIT | 2026-10-19 | 13 MB | Slow |
| [trycua/cua](https://github.com/trycua/cua) | 36.4k | MIT (Spaces and Driver Bench are FSL-1.1-MIT) | 2026-12-19 | 826 MB | Very active |
| [bytebot-ai/bytebot](https://github.com/bytebot-ai/bytebot) | 11.1k | Apache-2.0 | 2025-09-12 | 19 MB | **Archived** |
| [microsoft/OmniParser](https://github.com/microsoft/OmniParser) | 25.7k | Code: CC-BY-4.0 (repo licence; the README badge says MIT). Weights: v3 detector and captioner are MIT since July 2026; older Ultralytics detectors are **AGPL** | 2026-11-25 | 51 MB | Active |
| [browser-use/browser-use](https://github.com/browser-use/browser-use) | 123.9k | MIT | 2026-12-16 | 43 MB | Very active (browser only) |
| _Newer or extra_ | | | | | |
| [vercel-labs/agent-desktop](https://github.com/vercel-labs/agent-desktop) (Feb 2026) | 29.3k | Apache-2.0 | 2026-12-18 | 80 MB | Very active |
| [microsoft/UFO](https://github.com/microsoft/UFO) (UFO³) | 10.2k | MIT | 2026-10-30 | 101 MB | Active |
| [CursorTouch/Windows-MCP](https://github.com/CursorTouch/Windows-MCP) | 13.1k | MIT | 2026-12-14 | 14 MB | Active |
| [mediar-ai/terminator](https://github.com/mediar-ai/terminator) | 1.7k | MIT | 2026-06-02 | 52 MB | Slowing |
| [openclaw/Peekaboo](https://github.com/openclaw/Peekaboo) (macOS) | 5.6k | MIT | 2026-12-19 | 634 MB | Active |
| [OpenAdaptAI/OpenAdapt](https://github.com/OpenAdaptAI/OpenAdapt) | 1.9k | MIT | 2026-12-19 | 249 MB | Active |
| [microsoft/fara](https://github.com/microsoft/fara) (Fara 1.5 models) | 6.3k | MIT | 2026-09-22 | 10 MB | Model release |
| [xlang-ai/OpenCUA](https://github.com/xlang-ai/OpenCUA) (models and data) | 0.9k | MIT | 2026-05-25 | 48 MB | Research |
| [showlab/ShowUI](https://github.com/showlab/ShowUI) (grounding VLA) | 1.9k | Apache-2.0 | 2026-04-24 | 28 MB | Research |

### 2.2 Android agents and tools

| Project | Stars | Licence | Last push | Repo size | Status |
|---|---:|---|---|---:|---|
| [droidrun/mobilerun](https://github.com/droidrun/mobilerun) (was **DroidRun**) | 10.4k | MIT | 2026-12-17 | 110 MB | Very active |
| ↳ [droidrun/mobilerun-portal](https://github.com/droidrun/mobilerun-portal) (on-device app) | 0.5k | **AGPL-3.0** | 2026-12-19 | 12 MB | Active: **don't copy** |
| [minitap-ai/mobile-use](https://github.com/minitap-ai/mobile-use) | 3.5k | Apache-2.0 | 2026-12-18 | 24 MB | Active |
| [TencentQQGYLab/AppAgent](https://github.com/TencentQQGYLab/AppAgent) | 6.9k | MIT | 2025-03-19 | 3 MB | Stale |
| [X-PLUG/MobileAgent](https://github.com/X-PLUG/MobileAgent) (Mobile-Agent v1→v3.5, GUI-Owl) | 9.5k | MIT | 2026-12-14 | 462 MB | Active |
| [web-infra-dev/midscene](https://github.com/web-infra-dev/midscene) | 16.0k | MIT | 2026-12-18 | 918 MB | Very active |
| [bytedance/UI-TARS](https://github.com/bytedance/UI-TARS) (model and parser) | 11.7k | Apache-2.0 | 2026-01-27 | 43 MB | **Archived** |
| [Genymobile/scrcpy](https://github.com/Genymobile/scrcpy) | 158.6k | Apache-2.0 | 2026-12-18 | 9 MB | Very active |
| [openatx/uiautomator2](https://github.com/openatx/uiautomator2) | 8.6k | MIT | 2026-12-19 | 3 MB | Active |
| [openatx/adbutils](https://github.com/openatx/adbutils) | 1.1k | MIT | 2026-11-17 | 0.5 MB | Active |
| _Newer or extra_ | | | | | |
| [zai-org/Open-AutoGLM](https://github.com/zai-org/Open-AutoGLM) (Dec 2025) | 26.8k | Apache-2.0 | 2026-03-06 | 5 MB | Quiet since March |
| [google/artemis](https://github.com/google/artemis) (Aug 2026) | 19.2k | Apache-2.0 | 2026-10-01 | 25 MB | Active |
| [wangzan101/Mika](https://github.com/wangzan101/Mika) (Oct 2026, Kotlin on-device) | 11.8k | Apache-2.0 | 2026-12-19 | 417 MB | Very active |
| [joungminsung/OpenPhoneUse](https://github.com/joungminsung/OpenPhoneUse) (Nov 2026, Kotlin on-device) | 0.2k | MIT | 2026-12-19 | 36 MB | Very active |
| [mobile-next/mobile-mcp](https://github.com/mobile-next/mobile-mcp) | 11.5k | Apache-2.0 | 2026-12-17 | 5 MB | Active |
| [google-research/android_world](https://github.com/google-research/android_world) (benchmark) | 1.1k | Apache-2.0 | 2026-11-10 | 21 MB | Active |
| [nano-muse/nanoMuse](https://github.com/nano-muse/nanoMuse) | 4.7k | **GPL-3.0** | 2026-12-19 | 115 MB | Active: **don't copy** |
| [Ayush0Chaudhary/blurr](https://github.com/Ayush0Chaudhary/blurr) (Panda) | 1.0k | **Personal/non-commercial** | 2026-01-13 | 13 MB | **Don't copy** |
| [senzhk/ADBKeyBoard](https://github.com/senzhk/ADBKeyBoard) (used by Open-AutoGLM) | 2.0k | **GPL-2.0** | 2026-08-09 | 1 MB | **Don't bundle** |

### 2.3 Building blocks (dependencies, not agents)

| Library | Licence | Use in Jester |
|---|---|---|
| [python-mss](https://github.com/BoboTiG/python-mss) | MIT | Fast multi-monitor capture |
| [pynput](https://github.com/moses-palmer/pynput) | **LGPL-3.0** | Mouse and keyboard injection and listening. OK as an **unmodified pip dependency** (dynamic import, no code copied). Needs your sign-off, see §5. |
| [Python-UIAutomation-for-Windows](https://github.com/yinkaisheng/Python-UIAutomation-for-Windows) | Apache-2.0 | Windows UIA tree |
| pyobjc (ApplicationServices / AX) | MIT | macOS AX tree, `NSWindow.sharingType` |
| pyatspi / AT-SPI over D-Bus | LGPL-2.1 | Linux tree (dynamic dependency only) |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | MIT | Local speech-to-text (optional extra) |
| [uiautomator2](https://github.com/openatx/uiautomator2) + [adbutils](https://github.com/openatx/adbutils) | MIT | ADB mode: hierarchy dump, input, screenshots. It pushes a temporary `u2.jar` run via `app_process`, so **no APK install** (from general knowledge of v3; to re-check in Phase 5). |
| [scrcpy](https://github.com/Genymobile/scrcpy) | Apache-2.0 | Live phone view in ADB mode (external binary) |
| PySide6 / Qt 6 | LGPL-3.0 (dynamic linking) | HUD and command bar (see §6) |
| [window-vibrancy](https://github.com/tauri-apps/window-vibrancy) | Apache-2.0 / MIT | Reference for native blur APIs (DWM acrylic, NSVisualEffectView). We reimplement the few calls through ctypes and pyobjc. |
| [litellm](https://github.com/BerriAI/litellm) | MIT core plus a proprietary enterprise folder ("Other") | **Not used**: too heavy for the 150 MB / 2 s budget. A thin provider layer of our own covers every provider (see §4). |

### 2.4 Skydive-specific alternatives (added after your review)

After Skydive launched on 14 Dec, about 30 "open Skydive" repos appeared in five days. Below are the ones with real traction or ideas worth taking. **Caution:** they are all under a week old. Some star counts rose implausibly fast (Freefall gained 33k in 4 days), and none has a track record. We take **ideas only** and copy no code, even where the licence would allow it.

| Project | Stars | Licence | Stack | Platforms | What's worth taking |
|---|---:|---|---|---|---|
| [walidboulanouar/freefall](https://github.com/walidboulanouar/freefall) | 33.5k | MIT | Python brain + native Mac app | macOS (Win/Linux preview) | A **planner that streams one command per line, each executed as it arrives**, so the first action starts before the reply ends. A change-gated, timestamped screen stream. A small "decision model" (for me? done? risky?). A fake provider and dry-run mode that need no key. `doctor --ping` |
| [saadkamal/opensky](https://github.com/saadkamal/opensky) | 6.1k | MIT | JS (Electron, ~130–190 MB updates) | macOS, Win, Linux (X11, Hyprland, GNOME Wayland via portal) | A **local fast path**: "scroll down" (in 70+ languages) and "point to Search" are answered from the a11y tree **without a model call**. A manual "show numbers / click 2" mode. Sending, buying or deleting always asks; paying and deleting never auto-run |
| [lymvista/DeskDive](https://github.com/lymvista/DeskDive) | 3.9k | Apache-2.0 | Rust, 14–18 MB binary | Linux (X11+Wayland), macOS, Win | **Takeover deadband** (small jitter ignored) and **release all held keys and buttons on pause**. **Approvals can't come from synthetic or MCP input**, only a physical click. HUD excluded from frames. ~11 ms stop acknowledgement. A 5-role inference router |
| [web-casa/divemakeup](https://github.com/web-casa/divemakeup) | 1.0k | Apache-2.0 (LICENSE file) | Go, ~30 MB | macOS 14+, Win, Linux | **Read-only by default**: it annotates until you allow acting |
| [icodehq/icode-dive](https://github.com/icodehq/icode-dive) | 0.6k | Apache-2.0 | Go | Desktop | **Real streaming** via realtime models (Qwen-Omni-Realtime, Gemini Live: audio + frames + tools in one session). Its own eval: realtime models are good executors for short explicit commands, weak planners. A Confirm pill **next to the target** with a countdown ring and hover-to-pause. Replay never re-executes |
| [EschatiaLabs/localdive](https://github.com/EschatiaLabs/localdive) | 0.5k | Apache-2.0 | Python + Qt | macOS, Win, Linux (X11) | Fully local via Ollama. A tiny decision model reading **first-token logprobs**. "Show me" mode (point, never click). Uses the **same Python + Qt stack we chose** |
| [Valen-Team/open-skydive](https://github.com/Valen-Team/open-skydive) | 0.4k | Apache-2.0 | JS | macOS, Win, Linux | **"Dual" verification**: before an auto-click on raw coordinates, an independent location check on an unmarked screenshot. Esc once = interrupt, twice = exit. Local Sherpa-ONNX speech (134 MB) |
| [MiG-NJU/MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) | 0.3k | Apache-2.0 | Python + Swift | macOS, Win, Android (app + ADB) | Acts before you finish speaking. On-device streaming ASR (SenseVoice-Small int8, ~20 ms partials). A draw/ink overlay mode |
| [milind-soni/tiptour-macos](https://github.com/milind-soni/tiptour-macos) | 0.8k | MIT (fork of Clicky) | Swift | macOS | Voice tour-guide UX for point mode |
| [Steelman-Labs/open-skydive](https://github.com/Steelman-Labs/open-skydive) | 0.2k | Apache-2.0 | Python | macOS | — |
| [fundotinc/joyride](https://github.com/fundotinc/joyride) | 0.6k | MIT | Kotlin | Android 13+ | A client for **OpenAI's own Skydive service** (needs a ChatGPT Pro plan), not an open agent. Only shows that Android Quick Settings tile start/stop works well |
| [colonelpanic8/freefall](https://github.com/colonelpanic8/freefall) | 0.3k | MIT | Rust | Linux, Win, Android | Also an **unofficial client of OpenAI's Skydive**: not model-agnostic |
| [Samraaj/Pocketdive](https://github.com/Samraaj/Pocketdive) | 0.2k | **GPL-3.0** | TS | — | Don't copy |
| [sleep2agi/Awesome-SkyDive](https://github.com/sleep2agi/Awesome-SkyDive) | — | — | list | — | Index of the above |

**What changes in Jester because of these** (recorded in ARCHITECTURE.md §9):
1. **Streaming actions**: parse and gate each action as soon as it has streamed in (Freefall).
2. **Local fast path**: trivial commands and "point to X" matched against the a11y tree with no model call (Opensky).
3. **Takeover deadband plus release of held inputs** on pause (DeskDive).
4. **Approval requires physical input**: synthetic events can never press Approve (DeskDive).
5. **Optional second check for raw-coordinate clicks** before any auto-run risky click (Valen "Dual").
6. **Fake provider plus dry-run mode** for tests and first-run demos (Freefall).
7. **Manual numbers mode** ("show numbers", "click 7") built on our set-of-marks (Opensky).
8. **Realtime streaming provider** (Gemini Live) as a later, optional provider kind for true live video and voice. The core loop stays turn-based (iCode Dive eval).

---

## 3. Comparison: architecture, grounding, models, platforms

"Grounding" means how the agent turns "click Send" into an exact screen position.

| Project | Architecture | How it grounds clicks | Models | Platforms | Footprint | Licence |
|---|---|---|---|---|---|---|
| **UI-TARS-desktop** | Electron app plus "operators" (local computer, remote, browser). Screenshot → VLM → parsed action. | **Native coordinates** from the UI-TARS model, which outputs `click(start_box='(x,y)')` (UI-TARS-1.5: absolute pixels on the smart-resized image). Parser rescales to the screen. | UI-TARS-1.5 / Seed-VL through OpenAI-compatible endpoints | Win, macOS, browser | Heavy (Electron, ~200 MB+) | Apache-2.0 |
| **Agent-S (S3)** | A "generalist" planner plus a separate **grounding model**, with Behaviour Best-of-N over several rollouts. Now has a notarised Mac app with a local-sandbox mode. | Planner describes the element in words; the grounding model (e.g. UI-TARS-1.5-7B) returns pixels. Can also use the a11y tree. | Any (OpenAI, Anthropic, Gemini, OpenRouter, Ollama) plus a grounder | macOS, Win, Linux | Medium | Apache-2.0 |
| **Open Interpreter OS mode** | Was a Python screenshot loop with OCR and icon matching (2024). The current project is a Rust coding agent; **OS mode is gone**. | Was OCR text search plus icon detection, then click on the found text | Was GPT-4V | Was all desktop | n/a | Now Apache-2.0. The 2024 Python releases were AGPL-3.0 from memory, so nothing reused. |
| **self-operating-computer** | Simple loop: screenshot → model → pyautogui. | Three modes: raw percentage coordinates, **OCR** (click text by ID), and **set-of-marks** (YOLO boxes labelled with numbers). | GPT-4o/4.1, o1, Gemini, Claude 3, Qwen-VL, LLaVA via Ollama | Win, macOS, Linux | Small (13 MB repo) | MIT |
| **Cua** | Platform: `cua-driver` for **background** desktop automation on all three OSes, Lume VMs and sandboxes, an agent SDK, CUA-S1 model, benchmarks. | Composed agents: planner plus grounder (UI-TARS, OmniParser, etc.); the driver reads the a11y tree | Many, via its SDK | macOS, Win, Linux, VMs | Large (826 MB repo) | MIT (+ FSL parts) |
| **Bytebot** | Self-hosted agent driving a **containerised Linux desktop** (Docker, VNC). | Claude-style computer-use coordinates | Anthropic, OpenAI, Gemini | Linux in Docker | Medium | Apache-2.0 (archived) |
| **OmniParser** | Screen **parser**, not an agent: screenshot → interactable-region detector (YOLOv9-E v3) + Florence-2 icon captioner → labelled elements. | Produces **set-of-marks** from pixels, so any LLM can pick "element 17". Works on any app, including ones without accessibility. | Model-agnostic | Any (pixels in) | Heavy: PyTorch plus about 1 GB of weights, GPU preferred | CC-BY-4.0 code, MIT v3 weights |
| **browser-use** | Playwright/CDP browser agent. | Extracts interactive DOM and a11y elements as an **indexed list**; model picks an index. | Any LLM | Browser only | Medium | MIT |
| **agent-desktop** (new) | Rust CLI and **C library**, no model inside. Snapshot → refs → act → re-snapshot. Acts headlessly through a11y APIs, without moving the pointer. | **Accessibility tree** (AX, UIA, AT-SPI) with per-snapshot refs; `STALE_REF` detection | None (you bring the loop) | macOS, Win, Linux | Small native binary | Apache-2.0 |
| **UFO³** | Windows-first multi-agent, now "Galaxy" across devices. | **Hybrid UIA plus vision** control detection | GPT family, OpenAI-compatible | Win (+ Linux, Android devices) | Medium | MIT |
| **DroidRun → Mobilerun** | Python framework plus the **Portal** app (an AccessibilityService exporting the UI tree over ADB/TCP). Recording, credential vault with screenshot masking, MCP. | **A11y tree with indices**; vision optional (`--vision`) | Any (hosted models, OpenAI, Anthropic, Gemini, Ollama…) | Android, iOS | Framework medium; Portal APK | MIT framework, **AGPL Portal** |
| **mobile-use (minitap)** | LangGraph multi-agent (planner, orchestrator, executor…) over ADB. | **UI hierarchy** first; struggles with games (no a11y data) | OpenAI-compatible, Anthropic, MiniMax, local | Android, iOS | Medium | Apache-2.0 |
| **AppAgent** | Two phases: **explore and learn** (writes per-app docs), then deploy. ADB control. | `uiautomator dump` XML → **numbered labels drawn on the screenshot** | GPT-4V, Qwen-VL | Android | Tiny | MIT |
| **Mobile-Agent** | v1: pure vision (OCR plus icon detection); v2: multi-agent with reflection; v3/3.5: the **GUI-Owl** native GUI model family (2B–235B). | v1 OCR and detection; v3+ **native coordinates** from GUI-Owl | GPT-4o / Qwen-VL, GUI-Owl | Android, PC, web | Varies | MIT |
| **Midscene.js** | JS SDK and YAML flows for natural-language UI automation and testing. | **Pure vision**: VLM returns boxes and coordinates (Qwen-VL, UI-TARS, Gemini, Doubao) | Vision models | Web, Android (adb), iOS | Large monorepo, light SDK | MIT |
| **UI-TARS (model)** | End-to-end GUI model with a desktop and mobile action space (`long_press`, `press_home`, `press_back`, `open_app`…). | **Native coordinates** (v1: 0–1000; v1.5: smart-resized pixels) | UI-TARS-1.5-7B (Ollama/vLLM/HF) | Desktop, Android | 7B model | Apache-2.0 |
| **Open-AutoGLM** | Phone agent framework plus **AutoGLM-Phone-9B** model; ADB or HDC (HarmonyOS); text via ADB Keyboard. | **Native coordinates** (normalised) from the model | AutoGLM-Phone-9B, OpenAI-compatible | Android, HarmonyOS | Small framework, 9B model | Apache-2.0 |
| **ARTEMIS** (Google, new) | ADB-tethered test automation with its own loop; integrates with coding agents; self-reports 99%+ on AndroidWorld. | OCR plus visual grounding (README; not checked in depth) | Gemini family (from README) | Android | Medium | Apache-2.0 |
| **Mika** (new) | Kotlin, on-device. Works on a **hidden background virtual screen** so you keep using the phone. Also does calls, a sandbox and MCP. | AccessibilityService tree plus screenshots | Your own keys (OpenAI, Gemini…) | Android | Large app | Apache-2.0 |
| **OpenPhoneUse** (new) | Kotlin, on-device, **no PC, root or ADB**. One AccessibilityService; asks for confirmation before payments. | AccessibilityService text plus screenshot | ChatGPT sign-in, OpenAI, Claude, Gemini, Grok, OpenRouter, **Ollama** | Android 11+ | ~36 MB repo | MIT |
| **mobile-mcp** | MCP server for agents to drive devices. | A11y tree first, screenshot coordinates as fallback | Any MCP client | Android, iOS | Small | Apache-2.0 |
| **scrcpy** | Mirror and control over ADB (H.264 stream). | n/a | n/a | Android | Tiny | Apache-2.0 |
| **uiautomator2** | Python wrapper over Android UiAutomator. | Hierarchy XML plus selectors | n/a | Android via ADB | Tiny | MIT |

### What the landscape tells us

1. **Accessibility-tree grounding is winning for reliability and cost.** agent-desktop, Cua Driver, Windows-MCP, UFO, Mobilerun, mobile-use and mobile-mcp all lead with the tree and fall back to vision. A cheap text model can click accurately when it picks "element 17" instead of guessing pixels.
2. **Native-coordinate models are the fallback for apps with no a11y data** (games, canvas apps, custom-drawn UIs): UI-TARS-1.5, GUI-Owl, AutoGLM-Phone, Qwen-VL, Fara. Each uses a **different coordinate convention**, so the convention must be set per model in config, not hard-coded.
3. **OmniParser-style pixel parsing** fills the gap for weak models on apps without a11y, but it needs PyTorch, so it is an optional extra, never a default.
4. **Two strong projects were archived this year** (UI-TARS-desktop, Bytebot). Open Interpreter dropped OS mode. Depending on someone else's agent loop is risky; owning a small loop and reusing **leaf libraries** is safer.
5. **On-device Android agents in Kotlin now exist with permissive licences** (OpenPhoneUse MIT, Mika Apache-2.0), which shows the AccessibilityService-only design works without a PC. The best-known one (Mobilerun Portal) is **AGPL**, so we write our own service from scratch.

---

## 4. Models and grounding conventions (input to Phase 2)

Most providers on your list speak the **OpenAI Chat Completions** wire format, so one HTTP client covers them: Ollama, LM Studio, Groq, OpenRouter, Cerebras, Mistral, GitHub Models, NVIDIA NIM, Cloudflare Workers AI (OpenAI-compatible endpoint), Hugging Face router, SambaNova, Together, xAI, DeepSeek, OpenAI, and Gemini's OpenAI-compatible endpoint. **Anthropic** needs its own Messages adapter. A native Gemini adapter is optional (better image handling). Three adapters cover everything.

Coordinate conventions for the model catalogue. UI-TARS and AutoGLM were checked against their source code on 19 Dec; the rest come from general knowledge and are pinned by conformance fixtures:

| Model family | Output format | Normalisation |
|---|---|---|
| UI-TARS-1.5 | `click(start_box='(x,y)')` | **absolute pixels of the smart-resized image** (factor 28, max 16384·28² px), verified in `README_coordinates.md` |
| Qwen2.5-VL | absolute pixels | pixels of the **resized** input image (smart-resize to multiples of 28) |
| Qwen3-VL / GUI-Owl | `[x, y]` | 0–1000 relative |
| Gemini 2.x / 3.x | `[y, x]` or `[ymin, xmin, ymax, xmax]` | 0–1000, **y first** |
| AutoGLM-Phone | `do(action="Tap", element=[x,y])` | 0–1000 relative, verified in `phone_agent/actions/handler.py` |
| Claude computer use | `[x, y]` | absolute pixels of the image sent |
| Generic LLM (no grounding) | element ID from set-of-marks | n/a |

Free tiers change often and limits differ per model. Jester will **not** hard-code quotas. It treats HTTP 429 (and `Retry-After`) as the signal to fall back to the next provider in the chain, and `jester doctor` reports live status.

---

## 5. What we will reuse, and why

Rule: copy only MIT, Apache-2.0 or BSD code, keep notices, and credit it in NOTICE.md. GPL, AGPL and non-commercial code: **ideas only, reimplemented from scratch**.

### Use as dependencies (no code copied; credited in NOTICE.md)
| Component | Licence | Why |
|---|---|---|
| mss | MIT | Fastest pure-Python multi-monitor capture |
| pynput | LGPL-3.0 | Best cross-platform input injection and listening. **LGPL ≠ GPL**: allowed as an unmodified dynamic dependency, and we copy no code from it. **Your call:** OK to depend on it, or should I use a permissive-only stack (pyautogui BSD for injection plus our own platform hooks for listening)? I recommend pynput. |
| uiautomation (Windows) | Apache-2.0 | Windows UIA tree |
| pyobjc | MIT | macOS AX tree and window flags |
| faster-whisper | MIT | Local STT (optional `[voice]` extra) |
| uiautomator2, adbutils | MIT | ADB mode backend |
| scrcpy | Apache-2.0 | ADB live view (external binary, not bundled) |
| httpx | BSD-3 | Provider HTTP client |
| keyring | MIT | OS keychain storage |
| PySide6 | LGPL-3.0 (dynamic) | HUD and command bar, see §6 |
| OmniParser v3 weights | MIT (weights), CC-BY-4.0 (code) | Optional `[omniparser]` extra for apps with no a11y data. We call the model through our own small wrapper; CC-BY attribution goes in NOTICE.md. |
| AndroidX / Jetpack Compose / Kotlin coroutines / OkHttp / kotlinx.serialization / security-crypto | Apache-2.0 | Android app |

### Small code we may copy or adapt (permissive, with notices)
| From | Licence | What |
|---|---|---|
| bytedance/UI-TARS | Apache-2.0 | Action-string parser and `smart_resize` coordinate maths for UI-TARS / Qwen-VL outputs |
| self-operating-computer | MIT | Set-of-marks label drawing approach (small helper, likely rewritten) |
| AppAgent | MIT | XML-hierarchy → numbered-element prompt format (for ADB mode) |
| agent-desktop | Apache-2.0 | Ref/snapshot design (`STALE_REF`, per-snapshot ids). We copy the *design*, not code, since it is Rust. Optional runtime backend: if `agent-desktop` is on PATH, Jester can use it for richer trees. |

### Ideas only, written from scratch
| From | Licence | Idea |
|---|---|---|
| Mobilerun Portal | **AGPL-3.0** | Accessibility service that serialises the node tree with indices |
| nanoMuse | **GPL-3.0** | Cross-device agent design |
| Blurr / Panda | Non-commercial | Voice-first Android assistant UX |
| ADBKeyBoard | **GPL-2.0** | Text entry over ADB (we use uiautomator2's input or `ACTION_SET_TEXT` instead) |
| Agent-S | Apache-2.0 | Planner/grounder split, reflection after each step |
| Mobile-Agent v2 / mobile-use | MIT / Apache | Planner–actor–verifier roles |
| Mika | Apache-2.0 | Working on a hidden virtual display (future idea; not in scope) |
| Skydive | Proprietary | UX only: HUD, point mode, Esc×2, pause-before-risk. **Own visual design.** |

---

## 6. Desktop UI framework: Tauri or PySide6?

| | **PySide6 (Qt Quick/QML)** | **Tauri v2** |
|---|---|---|
| Process model | **One process**: Python agent and UI share memory and events | Rust shell plus system webview **plus** a Python sidecar for the agent, so 2–3 processes and an IPC layer |
| Idle RAM (estimate, to measure in Phase 3) | ~70–110 MB for Python + QtQuick | Tauri ~30–50 MB, plus WebView2/WKWebView helper processes (often 80–150 MB on Windows), plus the Python sidecar |
| Start time | ~0.8–1.5 s with lazy imports | Fast shell, but the sidecar start adds time |
| Spring animations at 60 fps | QML `SpringAnimation` / `Behavior`, GPU scene graph | CSS / JS (Framer Motion style) |
| Click-through, no focus, always on top | `Qt.WindowTransparentForInput`, `WindowDoesNotAcceptFocus`, per-region input mask | Supported, with per-OS quirks |
| Exclude from capture | `SetWindowDisplayAffinity` via ctypes on `winId()`; `NSWindow.sharingType` via pyobjc | Same native calls from Rust |
| Backdrop blur of the desktop | Native: DWM acrylic/Mica (Win 11), `NSVisualEffectView` (macOS); Linux falls back to a translucent fill | Same, via the `window-vibrancy` crate |
| Toolchain for contributors | Python only | Python **and** Rust **and** Node |
| Install size | PySide6-Essentials ~70 MB wheel | Small binary, but users still need Python for the agent |

**Recommendation: PySide6 (Essentials wheel, QML).** One language, one process, and it shares the agent's event loop. That makes "pause instantly when the user moves the mouse" and "hide the HUD for the instant of capture" simple and race-free. It also gives the most reliable path to the <150 MB idle and <2 s start targets. Heavy parts (faster-whisper, OmniParser, ADB) load lazily as optional extras.

---

## 7. Risks and limits found during research

1. **Wayland (Linux):** global input injection and listening, plus screen capture, are restricted. X11 works fully. Wayland needs the xdg-desktop-portal (ScreenCast and RemoteDesktop), which prompts the user, and a11y coverage varies. We document it and ship X11 first.
2. **macOS permissions:** Screen Recording plus Accessibility (plus Microphone for voice) must be granted to the *host binary*: Terminal, the Python app, or a bundled app. Onboarding must explain this.
3. **Android "restricted settings":** Android 13+ greys out the Accessibility switch for sideloaded apps until the user taps *App info → ⋮ → Allow restricted settings*. OpenPhoneUse documents the same thing, so onboarding must walk through it.
4. **Android developer verification (new in 2026):** on certified devices, apps must come from a *verified developer* to install. Enforcement started **30 Sept 2026 in four countries**, with **global rollout in 2027**. ADB installs are unaffected and Google offers an "advanced flow" for power users. **Action:** register a free developer identity for Jester's signing key before the first release, and document the ADB and advanced-flow paths.
5. **Google Play:** AccessibilityService apps must be real accessibility tools or get a narrow policy exception. We won't target Play; distribution is GitHub Releases only.
6. **AccessibilityService.takeScreenshot** is rate-limited (it errors if called too often; roughly 1 per second from general knowledge, to measure). It also can't capture `FLAG_SECURE` windows (banking apps, some password fields). MediaProjection is the fallback for higher frame rates and still respects `FLAG_SECURE`.
7. **Detecting user touch on Android** while our own gestures run is the hardest Android item. Plan: a full-screen `FLAG_WATCH_OUTSIDE_TOUCH` overlay plus accessibility interaction events, ignoring events inside our own gesture windows. **Prototype early in Phase 4.**
8. **"Live video" parity:** open and free models can't take continuous video, so frame diffing plus event-driven capture is the honest approximation. Latency will be worse than Skydive's.
9. **Apps that block accessibility or capture** (banking, DRM video, some games): Jester detects and reports these rather than guessing.

---

## 8. Sources

- OpenAI, "Meet Skydive", 14 Dec 2026 (updated 18 Dec): https://openai.com/index/meet-skydive/
- DataCamp, "What Is OpenAI Skydive?": https://www.datacamp.com/blog/openai-skydive
- Apideck, "Computer use agent vs API after OpenAI's 5x faster Skydive": https://www.apideck.com/blog/computer-use-agent-vs-api
- Computerworld, "ChatGPT's new Skydive computer-control agent raises cost and privacy concerns"
- daily.dev, "OpenAI's Skydive: a fast computer-use agent, tested early"
- GitHub REST API repository records for every repo listed above (fetched 2026-12-19)
- READMEs of OmniParser, agent-desktop, UI-TARS-desktop, Agent-S, Mobilerun, mobile-use, Open-AutoGLM, Cua, self-operating-computer, Mobile-Agent, Mika, OpenPhoneUse, Open Interpreter; LICENSE files of mobilerun-portal and blurr
- Android developer verification coverage: otf-kit.dev explainer, nxdevsolutions.com timeline, Google support article 17065026

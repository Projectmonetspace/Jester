# Jester

An open-source, lightweight assistant that sees your screen and operates it for you, using any AI model,
free or paid. It runs on Windows, macOS and Linux, and on Android as a native app. It can also drive an
Android phone from your computer over ADB.

> **Status: Phases 1–5 are done: the shared brain, the desktop app, the Android app and ADB mode.**
> `jester "do X"` works on your real desktop with the HUD; `jester app` stays resident with a command bar,
> hotkeys and push-to-talk. Tested end to end on Linux/X11. The Windows and macOS code is written but not
> yet run on real machines. The Android app (2.6 MB APK) and `jester --android` are tested on an emulator,
> not yet on real phones. Next: the benchmark (Phase 6).

```bash
uv sync --all-packages
uv run jester "open the downloads folder"                    # do it on this desktop, with the HUD
uv run jester "where is the export button" --point           # show me, don't click
uv run jester app                                            # stay running: Ctrl+Alt+J, hold Ctrl+Alt+V to talk
uv run jester --android "open the clock"                     # drive a USB-connected phone over ADB
uv run jester run --dry-run --stats "email Sam about lunch"  # offline demo, then where the time went
uv run jester doctor                                         # test every model in every profile (keys never shown)
uv run jester run --sim "email Sam about lunch"              # your real model, simulated screens
uv run jester --profile local-free run --sim "..."           # Ollama only, $0
uv run jester --demo-hud                                     # every HUD state, live on your screen
uv run pytest                                                # test suite (no network)
```

## On your desktop

| Do this | To |
|---|---|
| `jester "task"` | run one task, then exit. The terminal shows each step; the HUD shows them on screen |
| `jester app` | stay running (about 85 MB RAM idle, ready in 0.3 s). A tray icon appears where the desktop has one |
| **Ctrl+Alt+J** | open the command bar: type, **Tab** for *Do it* / *Show me*, **↑** for recent tasks, **Enter** to run |
| hold **Ctrl+Alt+V** | talk; release to run what you said (or to steer a running task). In the command bar it dictates into the field |
| **Esc Esc** or **Ctrl+Alt+X** | stop at once (held keys and buttons are released) |
| move the mouse, click, type | Jester pauses. **Resume** on the HUD continues |
| **Ctrl+Alt+H** | open or close the step panel |

Hotkeys live in `[desktop.hotkeys]` in the config (`jester config init`). Jester reads the
accessibility tree (UI Automation on Windows, AX on macOS, AT-SPI on Linux) so the model picks numbered
elements instead of guessing pixels; the grounder is used only when the tree has nothing to offer.
Approvals (send, delete, buy, submit, settings…) are answered only by a physical click on the HUD;
nothing on the screen can approve for you. Password, PIN, OTP and card steps are handed to you.
After typing, Jester checks the field really changed and tells the model if keyboard focus was elsewhere.

**Permissions and limits**

- **macOS:** allow your terminal (or the Jester app) under *Privacy & Security* → *Accessibility*, *Screen
  Recording* and *Input Monitoring*. Not yet tested on a real Mac.
- **Windows:** works without extra permissions; it can't control apps running as administrator unless Jester
  is too. Not yet tested on a real PC.
- **Linux/X11:** tested. Accessibility needs the AT-SPI bus (on by default in GNOME, KDE, Xfce). Apps
  built with Electron/Chromium expose their tree only with `--force-renderer-accessibility`.
- **Linux/Wayland:** limited. Wayland blocks global screen capture, input injection and hotkeys for normal
  apps. Run an XWayland session (or log in to an X11 session) for now; portal support is planned.
- **Voice:** `pip install 'jester[voice]'` (sounddevice, numpy, faster-whisper). The first press loads
  the speech model (~150 MB RAM while loaded). With the local engine audio never leaves your machine and
  the pill shows a live transcript; Groq and OpenRouter transcribe once, on release.

## The HUD

![HUD states, dark](docs/hud/hud-states-dark.png)

A small orb and a frosted pill sit at the top centre of the screen. The pill shows what Jester is doing
in at most 40 characters, plus a Stop button. Click the pill to open the step panel: the task, the
last 5 steps, the model and the host that served it, tokens and cost against the limit, and a box for
steering Jester mid-task. Drag the pill to move it. The orb has one colour and glyph per state:

| State | Look |
|---|---|
| listening | cyan, level bars and the live transcript ("Listening: open chrome and…") |
| thinking | violet, three juggling balls (Jester's mark) |
| acting | blue, a sweep around the orb; the ghost cursor shows each click with a ripple and each typing target with a box |
| pointing | rose, a marker with a label on the thing you asked about (point mode) |
| approval | amber, Approve / Cancel and a 5-second ring; silence means Cancel |
| paused | grey, Resume / Stop (shown when you take over or a step is yours, like card details) |
| done | green check, hides after 3 s |
| error | red, Retry |

The HUD never takes focus (except while you type in the steering box). Clicks pass through everywhere
except the pill and the panel. It follows the OS light/dark setting and appears on the monitor you're
using, and it honours the OS reduce-motion setting (`--reduce-motion` forces it). Windows and macOS hide
it from screenshots and screen sharing, so Jester never sees its own HUD. On Linux/X11 that isn't
possible: the HUD steps aside for the ~60 ms of each screenshot (if it can't in time, its rectangle is
painted over with the surrounding colour), and the pill uses a denser tint because it can't blur
what's behind it. If a click target sits under the pill, the HUD moves to the bottom of the screen.

`jester --demo-hud` plays a scripted task. It sends no clicks or keys and calls no model. `--theme
light|dark`, `--record demo.mp4` (needs ffmpeg) and `--shots DIR` render it offline.
See also [the panel](docs/hud/hud-acting-panel-dark.png), [light theme](docs/hud/hud-states-light.png),
[point mode](docs/hud/hud-pointing-light.png) and [the demo video](docs/hud/jester-hud-demo-dark.mp4).

## On Android

Download the APK from **Releases** (not on Google Play, which restricts Accessibility apps;
[why](docs/ANDROID.md#why-not-google-play)), install it, and follow the in-app setup: turn on Jester in
Accessibility (on Android 13+ first allow *restricted settings* in App info), allow notifications, add a key.

| Do this | To |
|---|---|
| type or say a task, tap **Go** (or open Jester as the digital assistant) | Jester works on the app you were in; a glass pill at the top shows each step |
| **Show me** | markers on screen instead of taps |
| touch the screen | Jester pauses; **Resume** on the pill continues |
| **Stop** on the pill or in the notification, or **volume-down twice** | stop at once |

Keys are encrypted with the Android Keystore. Build it yourself with `cd android && ./gradlew :agent:test
:app:assembleRelease` (the agent tests need only a JDK; the app needs the Android SDK). Full guide:
[docs/ANDROID.md](docs/ANDROID.md).

### From your computer, over ADB

With USB debugging on and the phone plugged in, `jester --android "do X"` drives it from the computer
with nothing installed on the phone. Touch the phone to pause, press Volume-down twice or Ctrl+C to stop;
approvals happen at the terminal. `--serial` picks a device, `--view` mirrors it with scrcpy. Typing is
ASCII only. Guide: [docs/ADB.md](docs/ADB.md).

## Models

| Profile | Planner (plans, picks numbered elements) | Grounder (pixels, only when the tree has no target) | Cost |
|---|---|---|---|
| **fast-cheap** (default) | OpenRouter `deepseek/deepseek-v4.1-flash-1214` (hosts: Sail Research → Morph → Perplexity → River → Cohere), then `…-1017`, `qwen/qwen4-35b-a3b`, newest free Gemini Flash | `qwen/qwen4-35b-a3b`, then Ollama `qwen4:35b-a3b` | ~$0.006–0.009 per 20-step task |
| **local-free** | Ollama `qwen4:35b-a3b` (37 GB) | the same | $0 |
| **max-quality** | Gemini 3.8 Flash (native computer use) | as fast-cheap | ~10x fast-cheap |

Per-task limit $0.05, warning at $0.03. `jester models --refresh` updates prices and looks for
Qwen-UI-Agent, which has no public weights or API yet (it would become the first grounder). Voice is
speech-to-text only: faster-whisper locally (`pip install 'jester[voice]'`) or Groq whisper-large-v3-turbo.

Keys: `OPENROUTER_API_KEY` for the default profile, `GEMINI_API_KEY` for the free-tier fallback and
max-quality, or none at all with Ollama. Store them with `jester keys set NAME` (OS keychain) or in a
`.env` file (see `.env.example`).

- [RESEARCH.md](RESEARCH.md): survey of OpenAI Skydive and the open-source agents.
- [ARCHITECTURE.md](ARCHITECTURE.md): design, safety model and phase plan.
- [docs/ANDROID.md](docs/ANDROID.md): the Android app: install, setup, safety, limits, Play Store policy.
- [docs/ADB.md](docs/ADB.md): driving a phone from your computer over ADB.
- [NOTICE.md](NOTICE.md): credits and licences.

Licensed under Apache-2.0.

# Jester

An open-source, lightweight assistant that sees your screen and operates it for you, using any AI model,
free or paid. It runs on Windows, macOS and Linux, and on Android as a native app. It can also drive an
Android phone from your computer over ADB.

> **Status: Phase 2 (the shared brain) is done, with the updated model setup. Phase 3 has started with the
> HUD (`jester --demo-hud`).** Real screen capture and input, the command bar and push-to-talk come next,
> then the Android app (Phase 4) and the ADB mode (Phase 5). Today you can run the agent against
> simulated screens.

```bash
uv sync --all-packages
uv run jester run --dry-run --stats "email Sam about lunch"  # offline demo, then where the time went
uv run jester doctor                                         # test every model in every profile (keys never shown)
uv run jester run --sim "email Sam about lunch"              # your real model, simulated screens
uv run jester --profile local-free run --sim "..."           # Ollama only, $0
uv run jester --demo-hud                                     # every HUD state, live on your screen
uv run pytest                                                # test suite (no network)
```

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
possible: the capture layer blanks the HUD's rectangle instead, and the pill uses a denser tint because
it can't blur what's behind it.

`jester --demo-hud` plays a scripted task. It sends no clicks or keys and calls no model. `--theme
light|dark`, `--record demo.mp4` (needs ffmpeg) and `--shots DIR` render it offline.
See also [the panel](docs/hud/hud-acting-panel-dark.png), [light theme](docs/hud/hud-states-light.png),
[point mode](docs/hud/hud-pointing-light.png) and [the demo video](docs/hud/jester-hud-demo-dark.mp4).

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
- [NOTICE.md](NOTICE.md): credits and licences.

Licensed under Apache-2.0.

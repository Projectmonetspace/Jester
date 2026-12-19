# Jester

An open-source, lightweight assistant that sees your screen and operates it for you, using any AI model,
free or paid. It runs on Windows, macOS and Linux, and on Android as a native app. It can also drive an
Android phone from your computer over ADB.

> **Status: Phase 2 (the shared brain) is done, with the updated model setup.** The desktop app (Phase 3),
> the Android app (Phase 4) and the ADB mode (Phase 5) are next. Today you can run the agent against
> simulated screens.

```bash
uv sync --all-packages
uv run jester run --dry-run --stats "email Sam about lunch"  # offline demo, then where the time went
uv run jester doctor                                         # test every model in every profile (keys never shown)
uv run jester run --sim "email Sam about lunch"              # your real model, simulated screens
uv run jester --profile local-free run --sim "..."           # Ollama only, $0
uv run pytest                                                # test suite (no network)
```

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

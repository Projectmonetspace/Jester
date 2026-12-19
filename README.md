# Jester

An open-source, lightweight assistant that sees your screen and operates it for you, using any AI model,
free or paid. It runs on Windows, macOS and Linux, and on Android as a native app. It can also drive an
Android phone from your computer over ADB.

> **Status: Phase 2 (the shared brain) is done.** The desktop app (Phase 3), the Android app (Phase 4) and
> the ADB mode (Phase 5) are next. Today you can run the agent against simulated screens.

```bash
uv sync --all-packages
uv run jester run --dry-run "email Sam about lunch"   # offline demo: simulated screens and a scripted model
uv run jester doctor                                  # check your keys and models (keys are never printed)
uv run jester run --sim "email Sam about lunch"       # your real model, simulated screens
uv run pytest                                         # test suite (no network)
```

Keys: set any one of `GEMINI_API_KEY`, `GROQ_API_KEY` or `OPENROUTER_API_KEY` (free tiers), or run Ollama
locally. Store them with `jester keys set NAME` (OS keychain) or in a `.env` file (see `.env.example`).

- [RESEARCH.md](RESEARCH.md): survey of OpenAI Skydive and the open-source agents.
- [ARCHITECTURE.md](ARCHITECTURE.md): design, safety model and phase plan.
- [NOTICE.md](NOTICE.md): credits and licences.

Licensed under Apache-2.0.

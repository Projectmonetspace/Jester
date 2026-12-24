# jester-core

The agent behind [Jester](https://github.com/Projectmonetspace/Jester), the open-source AI assistant that operates your computer or
Android phone. It has no GUI and no OS code:

- `loop.py`: observe → decide → gate → act → verify, with stop, pause/takeover, steering and limits.
- `providers/`: OpenAI-compatible (Ollama, LM Studio, Groq, OpenRouter, Cerebras, Mistral, GitHub Models,
  NVIDIA, Cloudflare, HF, SambaNova, Together, OpenAI, xAI, DeepSeek), Anthropic, Gemini, and a fake provider.
  `router.py` falls back on 429s, errors and missing keys.
- `grounding/`: parses JSON, UI-TARS and AutoGLM replies into the shared action schema, and converts each
  model's coordinate convention to screen fractions. Also builds the set-of-marks element list.
- `safety/`: the risk gate (approval / credential hand-off), injection flagging and per-task limits.
- `doctor.py`, `models.py`, `log.py`, `sim.py` (simulated screens for tests and `--dry-run`).

The contract (schemas, prompts, risk rules, conformance fixtures) lives in `/spec` and is bundled into the wheel.
Run the tests from the repo root with `uv run pytest`.

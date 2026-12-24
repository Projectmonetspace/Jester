# AI models for Jester: OpenRouter, Ollama, LM Studio, uncensored models and your own server

Jester works with any AI model: hosted, local, uncensored or your own. Paste a key and it picks a model for you, or name one in
the config file. Nothing in Jester is tied to one company.

| You have | Do this | Cost |
|---|---|---|
| An OpenRouter key | paste it in setup; it reaches hundreds of models from OpenAI, Anthropic, Google, DeepSeek, Qwen and others | what the model costs: about $0.0003 for a short task with the default models ([measured](RESULTS.md)) |
| A Gemini key | paste it in setup; the free tier works | $0 on the free tier, with daily limits |
| A key for OpenAI, Anthropic, xAI, Groq, Mistral, DeepSeek, Cerebras, Together or another built-in service | `jester keys set OPENAI_API_KEY`, then name the model in the config | what the model costs |
| Ollama or LM Studio | [name your model](#ollama) in the config; no key | $0 |
| Your own server (vLLM, llama.cpp, …) | [give Jester its address](#your-own-server) | $0 |

The config file is `config.toml` in `%APPDATA%\jester` (Windows), `~/Library/Application Support/jester` (macOS) or
`~/.config/jester` (Linux). `jester config init` writes one with every setting explained. In the downloads the command is
`jester-cli`.

## Local models

With a local model your screen never leaves your computer, and there are no fees. Jester needs two jobs done:

- **The planner** decides the next step. It can work from text alone, but it must follow a fixed answer format, so pick a model that
  is good at instructions, with a long context (64,000 tokens or more if you can).
- **The grounder** finds things in a screenshot when an app doesn't list its buttons. It must be able to see images.

Small models are easier to run and make more mistakes.

### Ollama

```toml
profile = "local-free"

[roles]
planner  = ["ollama:your-model"]
grounder = ["ollama:qwen3-vl:8b"]
```

Without `[roles]`, the `local-free` profile uses `qwen4:35b-a3b` for both (a 37 GB download). Ollama starts with a short context on
smaller graphics cards; raise it in Ollama's settings.

### LM Studio

Load a model, start LM Studio's local server, and use the name LM Studio shows:

```toml
profile = "local-free"

[roles]
planner  = ["lmstudio:your-model"]
grounder = ["lmstudio:your-vision-model"]
```

### Your own server

Any server that speaks the OpenAI API works. If it needs no key, the shortest way is to point the built-in `lmstudio` entry at it.
That entry needs no key and counts as free:

```toml
profile = "local-free"

[roles]
planner  = ["lmstudio:your-model"]
grounder = ["lmstudio:your-model"]

[providers.lmstudio]
base_url = "http://192.168.1.20:8000/v1"
```

To give the server a name of its own, or if it checks keys:

```toml
profile = "local-free"

[roles]
planner  = ["myserver:your-model"]
grounder = ["myserver:your-model"]

[providers.myserver]
kind     = "openai"
base_url = "http://192.168.1.20:8000/v1"
key_env  = "MYSERVER_KEY"     # needed: see below
billing  = "free"             # needed: see below
```

Two lines are easy to miss:

1. **`key_env`.** Without it Jester says *No model is set up yet*, even if your server needs no key. Name any variable and give it any
   value, for example `MYSERVER_KEY=none`.
2. **`billing = "free"`.** Without it Jester doesn't know the price and assumes a high one, about $0.02 a call. The task then stops
   at the $0.05 limit after about two steps.

Both were checked with Jester 0.6.2 against a stand-in server on 24 December 2026.

### Uncensored models

They work like any other model: name one from Ollama, LM Studio, OpenRouter or your own server. Jester adds no content filter of its
own, so the model decides what it will help with. Their names often contain "uncensored" or "abliterated".

**Jester's action rules stay on with every model.** Sending, buying, deleting and changing settings still wait for your click,
because fixed rules in Jester decide that, not the model.

### On the phone

In Jester for Android, open **Settings → Local model server** and type the address of your computer, such as
`http://192.168.1.20:11434/v1`. Choose the `local-free` profile, or type your model under **Custom planner chain**. Do this only on a
network you trust: Ollama asks nobody for a password.

## If it doesn't work

| Problem | Try |
|---|---|
| *No model is set up yet* | Check the model's name. For your own server, check that the variable in `key_env` has a value |
| It stops at the cost limit | Add `billing = "free"` to your server's settings |
| It repeats itself or loses track | Raise the context length, or use a larger model |
| It clicks the wrong place | Use a grounder that can see images |
| Anything else | `jester doctor` asks each model a small question and shows what works |

The same guide with more help on picking a model: [run Jester with a local or uncensored model](https://projectmonet.org/jester/local-ai-models/).

## Profiles: which model does what

| Profile | Planner (plans, picks numbered elements) | Grounder (pixels, only when the tree has no target) | Cost |
|---|---|---|---|
| **instant** (default) | Chooser: OpenRouter decision model `liquid/d1.3` picks the next click (`liquid/d1.3-ultra` when a screenshot is sent, then `typesafe/jev-1.14`); planner: `deepseek/deepseek-v4.1-flash-1214`, then `qwen/qwen4-35b-a3b`, thinking off | as fast-cheap | about $0.0003 per benchmark task ([measured](RESULTS.md)) |
| **instant-free** | Chooser: `perplexity/pplx-decider-v1.3:free`, `antdigital/lingdt-decision-fast-1.0:free`; planner: newest free Gemini Flash | free Gemini Flash | $0, rate-limited |
| **fast-cheap** | OpenRouter `deepseek/deepseek-v4.1-flash-1214` (hosts: Sail Research → Morph → Perplexity → River → Cohere), then `…-1017`, `qwen/qwen4-35b-a3b`, newest free Gemini Flash | `qwen/qwen4-35b-a3b`, then Ollama `qwen4:35b-a3b` | ~$0.006–0.009 per 20-step task |
| **local-free** | Ollama `qwen4:35b-a3b` (37 GB) | the same | $0 |
| **max-quality** | Gemini 3.8 Flash (native computer use) | as fast-cheap | ~10x fast-cheap |

### The chooser (instant profile)

Most steps are "click the next thing". A decision model answers that
through OpenRouter's [Decisions API](https://openrouter.ai/docs) as a typed choice over the element IDs on
screen, plus two yes/no questions in the same call: is the task done, and did the last action work. Its
pick is used only at 60% confidence or more (`planner.chooser_confidence`). Otherwise, or when it thinks
the task is done or the last step failed, or when the rule-based safety gate would stop or ask about the
click, the chat planner takes the step. The chooser only ever clicks: it never types, finishes a task or
approves anything.

### Zoom grounding

On a large screen a model sees a shrunken screenshot, so small targets are easy to
miss. When the screenshot was shrunk by half or more (a 4K monitor), or the same target is being looked
for a second time, Jester crops the area around the first guess and asks again at full detail. That costs
one extra call, and only in those cases. `zoom = "auto"` (default), `"always"` or `"off"` under
`[observation]` in `config.toml`.

Per-task limit $0.05, warning at $0.03. `jester models --refresh` updates prices and looks for
Qwen-UI-Agent, which has no public weights or API yet (it would become the first grounder). Voice
becomes text first, with the service of the key you saved (OpenRouter, Gemini or Groq) or with faster-whisper on your computer
([how](SETUP.md#install-with-python)).

Keys: `OPENROUTER_API_KEY` for the default profile (planner and chooser), `GEMINI_API_KEY` for the free-tier fallback and
max-quality, or none at all with Ollama. `jester setup` (or the setup screen) stores them in the OS
keychain. With no keychain (some Linux setups), a key is kept only until Jester closes unless you choose to save
it in a private `.env` file (`jester keys set NAME --file`, or the link in the setup window); keys found in that
file move to the keychain as soon as one works. A `.env` file you write yourself (see `.env.example`) works too.

### How setup suggests models

The rules are in `openrouter_picks` in
[the catalogue](../spec/models/catalog.json):

- **Recommended:** the default profile's first model that OpenRouter lists today.
- **Cheapest:** the lowest estimated cost per 20-step task, at OpenRouter's listed price. Only models
  that take images, reply in JSON, have at least 64K context and don't force reasoning are considered.
- **Smartest:** hand-picked, because OpenRouter publishes no quality score. Today that is Gemini 3.8
  Flash, the max-quality planner.
- **Free:** a hand-picked free vision model.
- **Fastest:** measured, never guessed.

The desktop and Android apps share these rules and are tested against the same fixture.

## Related

- [Set up Jester](SETUP.md)
- [Test results with real models](RESULTS.md)
- [Common questions](FAQ.md)

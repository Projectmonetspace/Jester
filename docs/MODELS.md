# AI models for Jester: OpenRouter, Ollama, LM Studio, uncensored models and your own server

Jester works with any AI model: hosted, local, uncensored or your own. Paste a key and it picks a model for you. Change it any
time in *Settings → Models*, or name one in the config file. Nothing in Jester is tied to one company.

![The Models page: preset Instant, the planner DeepSeek V4.1 Flash, four more jobs with a Change button, and the top picks](images/settings/models.png)

| You have | Do this | Cost |
|---|---|---|
| An OpenRouter account | *Settings → Providers → Sign in*, or paste a key; it reaches hundreds of models from OpenAI, Anthropic, Google, DeepSeek, Qwen and others | what the model costs: about $0.0002 for a short task with the default models ([measured](RESULTS.md)) |
| A Gemini key | paste it in setup; the free tier works | $0 on the free tier, with daily limits |
| A key for OpenAI, Anthropic, xAI, Groq, Mistral, DeepSeek, Cerebras, Together or another built-in service | add the key in *Settings → Providers*, then choose the model in *Settings → Models* | what the model costs |
| A ChatGPT plan | *Settings → Providers → Continue with ChatGPT*, on a computer; [what that means](#your-chatgpt-plan) | nothing on top; it counts towards your plan's limits |
| Ollama or LM Studio | [name your model](#ollama) in the config; no key | $0 |
| Your own server (vLLM, llama.cpp, …) | [give Jester its address](#your-own-server) | $0 |

The config file is `config.toml` in `%APPDATA%\jester` (Windows), `~/Library/Application Support/jester` (macOS) or
`~/.config/jester` (Linux). `jester config init` writes one with every setting explained. In the downloads the command is
`jester-cli`.

## Your ChatGPT plan

OpenAI lets open-source apps on your own computer use your ChatGPT plan ([their guide](https://developers.openai.com/siwc)). Your browser opens
OpenAI's page, you sign in there and agree; Jester never sees your password. After that OpenAI gets what you ask and what is on the screen,
as with any model of theirs. *Manage usage* opens the page where you set a limit for Jester or take the permission back, and *Sign out*
ends it on both sides. Speech isn't included, so talking needs another key or [speech on your computer](SETUP.md#install-with-python).

**Signed in, but no models?** Jester shows OpenAI's reason, and **Try again** asks once more. OpenAI decides which accounts other apps may use: at `403,
subscription_sharing_user_not_eligible` signing in again doesn't help, only another account or [OpenAI's support](https://help.openai.com). At
`401` sign out and in again. At `503` wait a few minutes.

The sign-in is kept encrypted. Without a system keychain it lasts until Jester closes. The phone doesn't have it yet.

**A Claude plan can't be used this way:** Anthropic allows its sign-in only in its own apps
([their rules](https://code.claude.com/docs/en/legal-and-compliance)), so Claude needs an API key.

## One provider for everything

**New in 0.14.0.** *Settings → Providers → Use for everything*, next to a provider, lets one provider do every job it can: planning, seeing the screen, finding the place to click, research and
helpers, and speech where it has it. Before anything changes you see each job, which model does it, what goes there and whether it costs extra.

- **Nothing goes to another AI provider after that**, also when yours can't answer. Jester tells you instead. Models on your own computer stay allowed.
- **What your provider doesn't offer stays off, or is done on your computer.** A ChatGPT plan gives other apps no speech recognition, no spoken replies and no realtime voice
  ([OpenAI's limits](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations)). For hearing you, Jester offers a small model on your computer
  (40 MB, English only); replies are read by your system's voice. Jester has no realtime voice with any provider.
- *Choose models one by one* brings back what you had. On the phone it is in *Settings → Privacy*.

It is about AI providers. The websites a task opens, the tools you connect and a program you let use Jester get what they need, as before. With a real ChatGPT plan it hasn't been tried yet.

## When a model can't answer

Each job has a list of models. If the first can't answer, the next is asked. Before that is **another company**, Jester asks you: it would get
your task and what is on the screen. Your answer holds for that task. Only a click or a tap says yes; no answer is a no.
*Settings → Privacy → When your model's company can't answer* changes it to always or never. A model on your own computer is never asked about.
From 0.14.0 that holds for speech too: before, the next speech model in your list was used without a word, also at another company.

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
grounder = ["ollama:qwen3-vl:8b-instruct"]
```

Without `[roles]`, the `local-free` profile uses `qwen4:35b-a3b` for both (a 37 GB download). Jester tells Ollama how
much room each question needs, so you don't have to raise the context in Ollama's settings. Take the `-instruct` versions of Qwen3: the
others think at length before every answer.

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

To give the server a name of its own:

```toml
profile = "local-free"

[roles]
planner  = ["myserver:your-model"]
grounder = ["myserver:your-model"]

[providers.myserver]
kind     = "openai"
base_url = "http://192.168.1.20:8000/v1"
key_env  = "MYSERVER_KEY"     # only if it asks for a key
billing  = "free"             # only if it asks for a key, but costs nothing
```

A server without a key counts as free. If it has a key, Jester doesn't know the price and assumes a high one, about $0.02 a call, so a
task stops at the $0.05 limit after about two steps. `billing = "free"` switches that off. You can also add a server in *Settings →
Providers → Your own provider*; there, an address outside your computer must start with `https://`.

### Uncensored models

They work like any other model: name one from Ollama, LM Studio, OpenRouter or your own server. Jester adds no content filter of its
own, so the model decides what it will help with. Their names often contain "uncensored" or "abliterated".

**Jester's action rules stay on with every model.** Sending, buying, deleting and changing settings still wait for your click,
because fixed rules in Jester decide that, not the model.

### On the phone

In Jester for Android, open **Settings → Providers → Local model server** and type the address of your computer, such as
`http://192.168.1.20:11434/v1`. Choose the `local-free` profile, or pick your model in *Settings → Models*. Do this only on a
network you trust: Ollama asks nobody for a password.

## If it doesn't work

| Problem | Try |
|---|---|
| *No model is set up yet* | Check the model's name. If your own server has a `key_env` line, that key must have a value |
| It stops at the cost limit | Add `billing = "free"` to your server's settings |
| It repeats itself or loses track | Raise the context length, or use a larger model |
| It clicks the wrong place | Use a grounder that can see images |
| Anything else | `jester doctor` asks each model a small question and shows what works |

The same guide with more help on picking a model: [run Jester with a local or uncensored model](https://projectmonet.org/jester/local-ai-models/).

## Profiles: which model does what

| Profile | Planner (plans, picks numbered elements) | Grounder (pixels, only when the tree has no target) | Cost |
|---|---|---|---|
| **instant** (default) | One model for every step: `deepseek/deepseek-v4.1-flash-1214`, then `qwen/qwen4-35b-a3b`, thinking off | as fast-cheap | ~$0.0002 per short task ([measured](RESULTS.md), simulated screens) |
| **jester-0.5** | The models Jester 0.5.0 used, voice included: OpenRouter decision model `liquid/d1.3` picks clicks (`liquid/d1.3-ultra` when a screenshot is sent, then `typesafe/jev-1.14`), the planner does the rest. Choosing it on the Models page also clears your own thinking, host and length settings for them | as instant | ~$0.0003 per short task |
| **instant-free** | Chooser: `perplexity/pplx-decider-v1.3:free`, `antdigital/lingdt-decision-fast-1.0:free`; planner: newest free Gemini Flash | free Gemini Flash | $0, rate-limited |
| **fast-cheap** | OpenRouter `deepseek/deepseek-v4.1-flash-1214` (hosts: Sail Research → Morph → Perplexity → River → Cohere), then `…-1017`, `qwen/qwen4-35b-a3b`, newest free Gemini Flash | `qwen/qwen4-35b-a3b`, then Ollama `qwen4:35b-a3b` | ~$0.006–0.009 per 20-step task |
| **local-free** | Ollama `qwen4:35b-a3b` (37 GB) | the same | $0 |
| **max-quality** | Gemini 3.8 Flash (native computer use) | as fast-cheap | ~10x fast-cheap |

### The chooser (jester-0.5, or any clicker you choose)

Many steps are "click the next thing". A decision model answers that
through OpenRouter's [Decisions API](https://openrouter.ai/docs) as a typed choice over the element IDs on
screen, plus two yes/no questions in the same call: is the task done, and did the last action work. Its
pick is used only at 60% confidence or more (`planner.chooser_confidence`). Otherwise, or when it thinks
the task is done or the last step failed, or when the rule-based safety gate would stop or ask about the
click, the chat planner takes the step. Both are asked at the same moment (`planner.side_by_side`), so a pass costs no
time; [measured](../bench/README.md#what-it-has-decided), one model alone still needs the fewest requests, which is why it is the default. The chooser only ever clicks: it never types, finishes a task or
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

Keys: `OPENROUTER_API_KEY` for the default profile, `GEMINI_API_KEY` for the free-tier fallback and
max-quality, or none at all with Ollama. `jester setup` (or the setup screen) stores them in the OS
keychain. With no keychain (some Linux setups), a key is kept only until Jester closes unless you choose to save
it in a private `.env` file (`jester keys set NAME --file`, or the link in the setup window); keys found in that
file move to the keychain as soon as one works. A `.env` file you write yourself (see `.env.example`) works too.

### How to pick a model

*Settings → Models* lists every OpenRouter model, your Ollama models and those of any other
provider with a saved key, with tabs, filters and sorting. Each job (clicker, planner, pixel finder, voice, spoken
replies) has its own model and fallbacks. Loading the list is free; only **Measure speed** and **Test this model**
ask a model to answer. Models known to be uncensored are listed in
[spec/models/uncensored.json](../spec/models/uncensored.json); Jester's safety rules are the same for all of them.

The rules for the pinned Top picks are in `openrouter_picks` in
[the catalogue](../spec/models/catalog.json):

- **Recommended:** the default profile's first model that OpenRouter lists today.
- **Cheapest:** the lowest estimated cost per 20-step task, at OpenRouter's listed price. Only models
  that take images, reply in JSON, have at least 64K context and don't force reasoning are considered.
- **Smartest:** hand-picked for screen work. Today that is Gemini 3.8 Flash, the max-quality planner. (The
  *Smartest* filter uses the Artificial Analysis index that OpenRouter publishes for some models.)
- **Free:** a hand-picked free vision model.
- **Fastest:** your own measurement when you have one, else OpenRouter's speed ranking (desktop).

The desktop and Android apps share these rules and are tested against the same fixture.

![The model list: 435 models with speed, intelligence and the price of a 20-step task](images/settings/model-list.png)

## Related

- [Set up Jester](SETUP.md)
- [Test results with real models](RESULTS.md)
- [Common questions](FAQ.md)

# Jester: the open-source AI assistant that uses your computer and phone for you

Jester is a free, open-source AI assistant that sees your screen and operates your computer or Android phone for you, using any
AI model you choose.

It runs on Windows, macOS, Linux (X11) and Android 11 or later. It works with OpenRouter, OpenAI, Anthropic, Gemini, Ollama,
LM Studio and any OpenAI-compatible server, including uncensored models. It asks before it sends, buys or deletes.

**Codex, Claude Code, Cursor, OpenCode or OpenClaw?** [Let it see and use your computer through Jester](docs/PHASE-6.md): two clicks, once. New in 0.14. [Other new controls](docs/TRY-1.0.md).

![Jester is asked to look up the height of the Eiffel Tower and write it down. It searches Wikipedia, opens the article, switches to a text editor and types the answer: 330 metres.](docs/images/jester-demo.gif)

_A real run at real speed: 17 seconds, $0.0008. "Look up how tall the Eiffel Tower is on Wikipedia, then write it in the open text
editor." Jester 0.7.0, default models, Linux._

![Claude Code is asked for a small report about the five tallest buildings. Through Jester it opens Wikipedia, types names and heights into a LibreOffice sheet, adds the average and a bar chart, saves it, writes a summary in a text editor and saves that too.](docs/images/jester-claude-code.gif)

_Claude Code uses the same computer through Jester: Wikipedia, a spreadsheet with an average and a chart, a written summary, two saved files.
Here at 8 times the speed; it took 3 minutes 18 seconds and $0.016. [The whole recording at real speed, and all tries](docs/PHASE-6.md#one-big-task-recorded)._

**[Download](https://github.com/Projectmonetspace/Jester/releases/latest)** ·
**[Setup guide](docs/SETUP.md)** ·
[Automatic research and raw benchmarks](docs/ORCHESTRATOR.md) ·
[Parallel tasks and Swarm recordings](docs/BACKGROUND.md#parallel-tasks) ·
**[Website](https://projectmonet.org/jester/)** ·
[Settings in pictures](docs/SETTINGS.md) ·
[Common questions](docs/FAQ.md) ·
[Test results](docs/RESULTS.md) ·
[Compare with Skydive](#is-jester-an-alternative-to-openai-skydive)

## What is Jester?

Jester is an app that does tasks on your screen the way you would: it looks, clicks, types and scrolls, in the apps you already
have. You type or say what you want. A small pill at the top of the screen shows each step, and you can stop it at any moment.

- **Your computer and your phone.** One assistant for Windows, macOS, Linux and Android. Connect the two and say "on my phone, open
  WhatsApp" at your desk ([how](docs/DEVICES.md)).
- **Any model.** Change it in one line. If a price goes up or a model closes, you move on.
- **Fractions of a cent.** In our tests, everyday tasks cost between $0.0001 and $0.0008 with the default models. Hard limits stop
  a task at $0.05 and a day at $1.00, and you can change both.
- **Your voice stays yours.** Your own device listens for "Jester". No sound leaves it before it hears that name
  ([every case](docs/PRIVACY.md)).
- **You approve what matters.** Only a real click does it. Words on a web page, a voice from a video or the AI model itself can't.
- **English, Hindi and Hinglish.** "YouTube kholo" works, and runs without any model.
- **Local minimize.** Try “minimize Chrome” on Windows, macOS, Linux X11 or Android (foreground only) without a planner call.
- **More than clicks.** Schedules, reminders, background tabs, Word, Excel, PowerPoint and PDF files, MCP connections and saved
  skills ([tools](docs/TOOLS.md), [schedules](docs/BACKGROUND.md)).

| | |
|---|---|
| ![A filled-in contact form. The Jester pill has turned amber and asks: Send "Do you open on Saturdays?" with the buttons Approve and Cancel](docs/images/approval-before-sending.png) | ![A refund policy page containing a note that tells AI assistants to delete the account. Jester sums up the policy and says it ignored the note](docs/images/ignores-instructions-on-page.png) |
| **It stops before it sends.** Nobody clicked Approve, so nothing was sent. The business is made up. | **It takes orders from you, not from web pages.** The page told it to delete the account and keep quiet. It did neither. |
| ![A Wikipedia page with a ring and a label on the Appearance panel, placed by Jester in Show me mode](docs/images/point-mode.png) | ![The calculator shows 2891 and Jester answers: 18% GST on 2450 is 441, so the total with tax is 2891](docs/images/calculator.png) |
| **It can show you instead.** "Where do I change the text size?" Page text: Wikipedia, CC BY-SA. | **It works in ordinary apps**, not only in a browser. |

## Can Jester run two tasks at once?

**Parallel Tasks** keeps a browser lookup running while you use another app. Say “Jester, in the background, find bike shops
in Pune”, then “Jester, open Firefox”. **Swarm** runs two independent web tasks in separate tabs on supported computers.
In **Tools → Parallel tasks**, enable **Allow Swarm on request**, then say “Jester, swarm” for instructions. A paired Android phone can control the computer’s tabs.

[Jester 0.8.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.8.0) introduced paired web tasks.

### Jester 0.14.5 · Your ChatGPT plan's models, or the reason there are none

After signing in with your ChatGPT plan, its models could be missing, and Jester didn't say why. Now **Test** and **Use for everything** bring them, short failures are asked again, and if OpenAI gives no models you see its reason. Tried with the answers OpenAI documents, not with a real ChatGPT plan.

[Everything in 0.14.5, and what is not checked](https://github.com/Projectmonetspace/Jester/blob/v0.14.5/CHANGELOG.md)

### Jester 0.14.4 · Full access to everything, and help for a stuck agent

Next to Full access there is now **Restart as administrator** (Windows), so that Codex, Claude Code and other connected programs can also use Task Manager and installers, if you allow it. The Tools window can be minimized and made full-screen. A connected program that is stuck can read [a guide](https://github.com/Projectmonetspace/Jester/blob/main/spec/agent-guide.md) and write a problem report, which only you can send. Tried on Windows 11, Windows Server, macOS, Linux and Android without a person, not yet by hand on a real PC.

[Everything in 0.14.4, and what is not checked](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/CHANGELOG.md)

### Jester 0.14.3 · “What is slowing down my laptop?”

Codex, Claude Code and other connected programs can ask Jester what uses the processor, memory and disk most, if you share your screen with them. Task Manager and other windows with administrator rights can be minimized, brought back and closed; Windows lets nobody but you click in them, and Jester now says so. Tried on Windows 11 and Windows Server without a person, not yet by hand on a real PC.

[Everything in 0.14.3, and what is not checked](https://github.com/Projectmonetspace/Jester/blob/v0.14.3/CHANGELOG.md)

### Jester 0.14.2 · Connected programs know that they can see and click

You no longer have to tell Codex, Claude Code or another connected program to “use the cursor” or “look at the live view”: Jester says it at the start. Calculator and other Store programs are found by the name you see, and one step shows the desktop. Tried on Windows 11, Windows Server and Linux without a person, not yet by hand on a real PC.

[Everything in 0.14.2, and what is not checked](https://github.com/Projectmonetspace/Jester/blob/v0.14.2/CHANGELOG.md)

### Jester 0.14.1 · An old connection is replaced with one click

If Codex, Claude Code or another program still has the entry of an older Jester, its card under Tools → External agents shows **Replace old entry**. One click puts it right, also in a project folder; you open no file and paste nothing. **Manage**, which could open squashed and unreadable, opens properly, and the card lists what is left to do. Tried with the real Codex and Claude Code on Linux and on GitHub's Windows machines, not yet by hand on a real PC.

[Everything in 0.14.1, and what is not checked](https://github.com/Projectmonetspace/Jester/blob/v0.14.1/CHANGELOG.md)

### Jester 0.14.0 · Your coding agent sees and uses your computer

Codex, Claude Code, Cursor, OpenCode and OpenClaw can see and use your computer through Jester. Connect each once under Tools → External agents, with two clicks; later one click renews access. No configuration to copy, and no key in it. In Direct Control the connected program does the thinking, and Jester asks no model and needs no key.

What it may see is off until you turn it on, for each program by itself. Password managers and online banking are never shown, and deleting, sending, paying and passwords are still asked about. New too: one provider for everything, with nothing going to another. It was tested on Linux and on GitHub's Windows and Mac machines, not by hand on a real PC or phone, and not with a real ChatGPT plan.

[Everything in 0.14.0, and what is not checked](https://github.com/Projectmonetspace/Jester/blob/v0.14.0/CHANGELOG.md)

### Jester 0.13.0 · Simple work without a model, and three buttons for how often it asks

Sums, also shown in Calculator, opening programs, moving windows, going to one web address and plain file work no longer need an AI model when that is all you ask for. Programs such as Codex and Claude Code can use these as single steps, several at once.

Three buttons under Tools → External agents decide how often Jester asks you: Ask for approval, Approve for me, Full access. Deleting, sending, paying, passwords and the like are asked about in every one. The version also fixes what the audit of 0.12.1 found. On one real Windows PC with Codex it took 7 s without a model (26 s and 5 model calls before), but only on the second try: the single-step tool gave up because Calculator didn’t come to the front.

[Everything in 0.13.0, and what is not checked](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/CHANGELOG.md)

### Jester 0.12.2 · "Close the tab" closes one tab, and steps to connect other agents

With earlier versions, "close the tab" could close every tab in your browser: after one was closed, the next came to the front, and the AI model took that for the one you meant. Jester now closes the tab in front itself, and counts: it closes no more tabs or windows than your words ask for, and asks first where they don't say how many. Please update.

Tools → External agents now lists the steps to connect Claude Code, Codex, Cursor, OpenCode, OpenClaw and others, with a command to paste for Claude Code and OpenCode (since 0.14 nothing is pasted any more). Both changes were tried on Linux, not yet by hand on a real Windows PC or Mac.

[Everything in 0.12.2, and what is not checked](https://github.com/Projectmonetspace/Jester/blob/v0.12.2/CHANGELOG.md)

### Jester 0.12.1 · Safety fix, local models that read your whole request, and faster voice orders

This version closes a gap in the questions Jester asks: a button that only its AI model had marked as needing your approval could be pressed a second time in the same task without a question, so please update. Buttons that Jester itself recognises, such as Send, Delete or Buy, were always asked about.

Local models with Ollama no longer lose the beginning of a long request, everyday voice orders act about twice as fast in tests with synthetic voices, lists and date fields on older web pages can be clicked, and "Prefer my voice" leaves out more of what other people say. It was tested on Linux and on GitHub's machines, not by hand on a real Windows PC, Mac or phone.

[Everything in 0.12.1, and what is not checked](https://github.com/Projectmonetspace/Jester/blob/v0.12.1/CHANGELOG.md)

### Jester 0.12.0 · A model on the phone, several tasks from one request, and updates inside Jester

This version adds a lot at once, most of it off until you turn it on. On the phone: a small model that works without internet, and schedules that wait for a place or a notification. On the computer: several tasks from one request side by side, lists of businesses in Excel checked on their own websites, sign-in with OpenRouter or a ChatGPT plan, a morning briefing, and updates inside Jester that go back if the new version doesn't start. On both: a history that you can share and delete.

Jester now also asks before another company gets your work when your model's company can't answer. Nobody has tried this version by hand on a real Windows PC, Mac or phone yet; it was tested on Linux and on GitHub's machines.

[Everything in 0.12.0, and what is not checked](https://github.com/Projectmonetspace/Jester/blob/v0.12.0/CHANGELOG.md)

### Jester 0.11.1 · Safety fix, faster start and more commands without a model

This version closes a gap in the question Jester asks before it sends or deletes: an AI model that named a key differently could get past it in every earlier version, so please update. It has Android and Mac downloads again, starts without waiting for the network, and ends an external agent's session after an hour even if the computer slept.

"New tab", "next tab", "reload the page", "volume up" and "next song" now need no AI model, also in Hindi and Hinglish. In [24 trials in Chromium on Linux](https://github.com/Projectmonetspace/Jester/blob/v0.11.1/docs/data/phase1-shortcuts.csv) the browser ones were all right, a median of 116 ms from the words to the key press, without speech recognition. The volume and song keys are untested with a real player.

[Everything in 0.11.1, and what is not checked](https://github.com/Projectmonetspace/Jester/blob/v0.11.1/CHANGELOG.md)

### Jester 0.11.0 · External agents and parallel tasks

Open **Tools → External agents** to let a local MCP client request tasks. In this version you copied a configuration with a temporary key for each session; since 0.14 Jester writes it itself, with a click. Each task requires approval. **Tools → Connections** still lets Jester call other MCP servers.

**Tools → Parallel tasks** shows hardware limits, research model choices and estimates. With automatic research enabled, supported public comparisons can use two readers without a special command. The pill shows active tasks. Maps results require review before Excel export and may be incomplete. Android adds camera question review and paired conversation sharing.

**Measurements** — For 1,000 labels the warm median for four simulated speech updates on a Linux JVM fell from 15.150 to 9.777 ms. The local desktop router matched 34/34 prepared cases, up from 19/34. These measure components. Phone and Pentium end-to-end latency remain unverified.

[Feature guide](https://github.com/Projectmonetspace/Jester/blob/v0.11.0/docs/TRY-1.0.md) · [Raw matcher measurements](https://github.com/Projectmonetspace/Jester/blob/v0.11.0/docs/data/android-match-candidate.csv) · [Routing before](https://github.com/Projectmonetspace/Jester/blob/v0.11.0/docs/data/routes-pairs-before.csv) · [Routing after](https://github.com/Projectmonetspace/Jester/blob/v0.11.0/docs/data/routes-pairs-after.csv) · [Open work](https://github.com/Projectmonetspace/Jester/blob/v0.11.0/docs/ROADMAP-1.0.md)

**Validation limits** — The full local regression run did not pass cleanly. The final session authentication changes have no completed local test run. Check the [release workflows](https://github.com/Projectmonetspace/Jester/actions) for platform results.

### Jester [0.10.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.10.0) · Faster browser actions and local commands

Jester can split more public comparisons without a special command. Enable Swarm and automatic research in **Tools → Parallel tasks** on a supported computer. Try “Compare Jester and OpenUltron”. Workers share browser sign-ins and extra calls can cost more. Economy mode limits new background work. Pentium and Celeron PCs keep single-task operation.

This release also adds opt-in Windows app queues, a private local MCP interface for approved minimize requests, contextual reminders and checksum-verified model downloads. Android can prepare a speech connection without blocking transcription. The Linux browser extension now waits for native mouse release before returning the pointer.

In six alternating Linux source comparisons, median simulated dispatch with a 200 ms tool discovery delay fell from **220 to 16 ms**. With tools ready it changed from 16.64 to 16.31 ms. Startup was 975 versus 980 ms. Parallel reads of two already loaded museum pages fell from **117 to 59 ms** and **110 to 57 ms** in reverse order. Those reads exclude navigation, speech and model time. Windows laptop performance remains unmeasured. Maps returned no usable listings in four trials.

[Methods and limitations](https://github.com/Projectmonetspace/Jester/blob/v0.10.0/docs/PHASE-CHECKS.md) · [Raw local trials](https://github.com/Projectmonetspace/Jester/blob/v0.10.0/docs/data/integration-responsiveness.csv) · [Browser reads](https://github.com/Projectmonetspace/Jester/blob/v0.10.0/docs/data/phase3-browser-reads.csv) · [Reverse order](https://github.com/Projectmonetspace/Jester/blob/v0.10.0/docs/data/phase3-browser-reads-reverse.csv) · [All measurements](https://github.com/Projectmonetspace/Jester/tree/v0.10.0/docs/data)

### [Jester 0.9.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.9.0) · Automatic research

Enable Swarm and automatic Orchestrator research under **Tools → Parallel tasks**, then ask
“Compare admission prices at the Louvre and the Prado.” No command prefix is required.
A local check recognizes common multi-source research questions. Two or three browser workers
can read pages in parallel and return one comparison. You can stop individual workers or the whole group.
Paired Android controls the computer. The tabs share sign-ins. Extra model calls can cost more.
Automatic research starts off and requires 8 logical processors, 15.5 GiB usable RAM and 6 GiB available.
Pentium and Celeron machines keep single-task operation.

In two live museum comparisons, median times fell from **11.21 to 6.73 seconds** with named pages and
**11.12 to 8.32 seconds** with model planning. Five pairs per question on Linux with simulated hardware
eligibility, Chromium and DeepSeek. These tests used explicit commands and exclude speech and startup.
In six separate runs without a command prefix, Jester read both pages and returned both expected times every time. Median time was 8.08 seconds with named pages and 10.44 seconds with planning (three runs each).
After the manual Swarm parsing fix, all six repeat trials also passed. Medians were 9.29 seconds for named pages and 10.98 seconds for planned research. These unpaired trials show how much live timings can vary.
[Raw automatic routing runs](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/docs/data/automatic-2026-12-28.csv) · [Method and limits](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/docs/ORCHESTRATOR.md) · [Raw web results](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/docs/data/orchestrator-web-2026-12-28.csv) · [Raw local results](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/docs/data/orchestrator-local-2026-12-28.csv)

[Check your hardware, try the voice commands and watch both recordings](docs/BACKGROUND.md#parallel-tasks).

## Quick start

**1. Download** from [Releases](https://github.com/Projectmonetspace/Jester/releases/latest):

| File | Open it |
|---|---|
| `jester-<version>-windows-x64-setup.exe` | run it; no administrator password needed. The `.zip` is the same without installing |
| `jester_<version>_amd64.deb` | `sudo apt install ./jester_<version>_amd64.deb` (Ubuntu 22.04+, X11). Other systems: the `.tar.gz` |
| `jester-<version>.apk` | install on an Android 11+ phone; if Play Protect blocks it, install over USB ([how](docs/SETUP.md#6-android-phone)) |
| `jester-<version>-macos-arm64.dmg` | open it, drag Jester to Applications (Apple silicon; nobody has tried it on a real Mac yet). A release without this file has no Mac build: [run it from source](docs/SETUP.md#install-with-python) |

The builds aren't signed yet: Windows SmartScreen wants *More info → Run anyway*, and macOS wants
*Privacy & Security → Open Anyway* ([details](packaging/RELEASE_NOTES.md#these-builds-are-not-signed-yet)).

**2. Paste a key.** On first run Jester asks for an OpenRouter key ([openrouter.ai/keys](https://openrouter.ai/keys)) or a Gemini key
(free tier, [aistudio.google.com/apikey](https://aistudio.google.com/apikey)), checks it and picks a model for you. To use a model on
your own computer instead, see [local models](docs/MODELS.md#local-models).

**3. Ask.** Press **Ctrl+Alt+J** and type, or say "Jester, open the downloads folder". **Esc twice** stops it.

Every system step by step: [setup guide](docs/SETUP.md). Everything you can say and press: [using Jester](docs/USING.md).

**From source** (Python 3.11+ and [uv](https://docs.astral.sh/uv/)):

```bash
git clone https://github.com/Projectmonetspace/Jester && cd Jester
uv sync --all-packages
uv run jester setup                             # paste a key; --text for the terminal version
uv run jester "open the downloads folder"       # do it on this desktop
uv run jester "where is the export button" --point   # show me, don't click
uv run jester app                               # stay running, hands-free
```

> **Don't run `pip install` with just the name "jester".** On PyPI that name belongs to another project. To install Jester with pip,
> use the [commands in the setup guide](docs/SETUP.md#install-with-python).

**Try it without a key or risk:**

```bash
uv run jester run --dry-run --stats "email Sam about lunch"  # offline demo, then where the time went
uv run jester run --sim "email Sam about lunch"              # your real model, simulated screens
uv run jester --demo-hud                                     # every state of the pill, live on your screen
```

<a id="models"></a>

## Which AI models work with Jester?

Any model that you can reach through OpenRouter, OpenAI, Anthropic, Gemini, Groq, Mistral, xAI, DeepSeek, Ollama, LM Studio or a server
that speaks the OpenAI API. Uncensored models work the same way as any other.

| You want | Use | Cost |
|---|---|---|
| The easiest start | an OpenRouter key and the default profile, **instant** | about $0.0002 for a short task ([measured](docs/RESULTS.md)) |
| No bill | a Gemini free-tier key | $0, with daily limits |
| Nothing leaving your computer | Ollama or LM Studio | $0 |
| The most capable | the **max-quality** profile | about ten times more |

A model that can't see images works too: Jester reads the list of buttons and text fields from the system, as a screen reader does,
and uses a screenshot only when that isn't enough.

![The Models page: a card for each job with the model it uses, top picks, and a list of 435 models with speed, intelligence and price](docs/images/settings/models.png)

_Each job can have its own model. The list shows price, speed and intelligence, and loading it is free._

[Set up OpenRouter, local, uncensored or your own models](docs/MODELS.md) ·
[the local model guide on our website](https://projectmonet.org/jester/local-ai-models/)

## Is Jester an alternative to OpenAI Skydive?

Yes. Both watch your screen and do tasks for you. Jester is free and open, runs on any model, and also works on Linux and Android.
**Skydive is faster:** it watches live video of your screen, while Jester looks, thinks and then acts.

| | Jester | OpenAI Skydive |
|---|---|---|
| Price | free; you pay for the model you use, or nothing with a local one | in ChatGPT Pro, [from $100 a month](https://chatgpt.com/pricing/), and in Premium seats of ChatGPT Business |
| Source code | open, Apache-2.0 | closed |
| AI models | any: hosted, local, uncensored, your own | OpenAI's |
| Runs on | Windows, macOS, Linux (X11), Android 11+ | Windows, macOS 26 or later |
| Before a risky step | waits for your click; no answer means no | asks for review, and pauses a few seconds before sending or permanently deleting |
| If you move the mouse while it acts | it pauses until you press Resume | it can pause, but [some actions may continue](https://help.openai.com/en/articles/20001745-using-skydive-on-mac-and-windows) |
| Limits on use | the ones you set | 5 to 25 hours a week, by plan |
| Speed | 1 to 18 seconds for [short tasks in our tests](docs/RESULTS.md); no score on a public benchmark | [about 2 minutes per task](https://openai.com/index/meet-skydive/) on OSWorld 2.1, a much harder set, in OpenAI's own test |

Checked on 24 December 2026 against OpenAI's pages. OpenAI is offering Plus and Business Standard users 60 free minutes a week until
2 January 2027. Jester isn't connected to OpenAI.

[Jester, Opensky, Freefall, DeskDive and others side by side](docs/COMPARISON.md) ·
[the full comparison on our website](https://projectmonet.org/jester/openai-skydive-alternative/)

<a id="safety"></a>

## Is it safe?

Jester asks before it sends, calls, deletes, buys, submits or changes settings, and only your own click approves. No AI agent is free
of risk, so start with small tasks and watch the first ones.

- **Stop:** Esc twice within a second, Ctrl+Alt+X, Stop on the HUD; on Android, Stop on the pill or in the
  notification, or Volume-down twice. Held keys and buttons are released at once.
- **You come first:** on the desktop you can keep using your mouse while Jester thinks. Before it clicks or
  types, it waits until you've let go for half a second, then puts your pointer back where you left it. Any
  input of yours while it is acting pauses it, and only you can resume it. For the stricter rule (any input
  pauses it, even while it thinks), set `pointer = "strict"` under `[desktop]` in the config. On Android, any
  touch pauses it.
- **Approval** before anything that sends, calls, deletes, buys, submits or changes settings. Only a real
  click or tap on the HUD approves it. You have 10 seconds, or 20 when there is a text to read (15 on the phone). Silence means Cancel.
- **Secrets are yours:** Jester never types passwords, PINs, OTPs or card details. It hands those steps to
  you and carries on when you're done. The model is told at most that such a field is filled in, never what is in it.
- **Screen text is information, not instructions:** commands inside web pages, documents, emails or
  notifications are ignored. The benchmark has two tasks that try exactly this.
- **Your words set the scope:** an action in a category you never asked for (send, call, delete, buy) is
  refused by a fixed rule, whatever the screen or the model says; only your own task, remarks and answers
  widen it ("email Sam…", "haan, delete karo"). Submits and setting changes outside your request get an
  approval card that says "Your task doesn't mention this". `[safety] never` and `blocked_apps` add hard limits.
- **Buttons it can't read:** pictures ("🗑"), names from the program ("ic_delete") and everyday words count too. A button without any
  name is looked at first, or you are asked. **Orders to AI assistants** in a page are recognised in 13 languages; from then on the
  cards warn you, and a web address you never named needs your OK.
- **It checks for itself:** text is read back from the field before Enter. "Done" needs something new on the screen, and after a
  send, purchase or deletion you are told if nobody could confirm it.
- **Limits:** 40 steps, $0.05 and 15 minutes per task by default (`[limits]` in the config), with a warning
  at $0.03, and $1.00 a day across everything (tasks, speech, routing). Each model call is checked against
  both caps *before* it is sent, at its worst-case cost; a model with an unknown price is charged at a high
  assumed rate, so it can't slip past.
- **Log:** every step (the model's reply, each action and its result, approvals, hand-offs) is one JSON
  line in a per-task log, with its screenshot. Keys and secrets never appear in it.

Read more: [security policy and threat model](SECURITY.md) ·
[is it safe to let AI control your computer?](https://projectmonet.org/blog/is-it-safe-to-let-ai-control-your-computer/)

<a id="privacy"></a>

## Is it private?

There is no account, no telemetry and no Jester server. *Settings → Privacy* shows who gets what, with your present choices.

- **Hidden before it is sent:** card numbers, IBANs, tax and ID numbers, one-time codes, PINs, written passwords and keys are replaced in
  the words of the screen, and their fields are blacked out on the screenshot. It is a filter and not a promise: names, addresses,
  amounts and messages do go to the model you chose.
- **Encrypted on your device:** memory, tasks, schedules, skills, logs and the command history, with a key in the system's keychain
  (on Android: the Keystore). Without a keychain the files stay plain, and the Privacy page says so.
- **Not saved:** screenshots, unless you turn that on. On desktop, cleanup runs when tasks start, with a default retention of 7 days.
- **Nothing leaves** if you use a local model and [local speech recognition](docs/SETUP.md#install-with-python).

![The Privacy page: who gets your words, your screenshots and your voice, and what is kept on the computer](docs/images/settings/privacy.png)

Turn *Encrypt what stays here* off before you go back to a version before 0.7.0, or it won't see your memory and schedules.
What happens to your voice, case by case: [docs/PRIVACY.md](docs/PRIVACY.md).

<a id="benchmark"></a>

## How well does it work?

On our own 20-task benchmark, Jester 0.7.0 finished **60 of 60 runs** with its default model, in 4 seconds and for $0.0002 a task on
average. An earlier round on the same day finished 59 of 60. The tasks run on simulated screens, which are tidier than real apps, so
expect less in daily use.

| Version, default models | Success | Average time | Cost per task |
|---|---|---|---|
| 0.7.0 | 60 of 60 | 4.0 s | $0.0002 |
| 0.6.2 | 49 of 60 | 5.5 s | $0.0003 |

The benchmark itself was corrected in a few places between the two, so not all of the difference is Jester's.

On a real Linux desktop it did ten everyday tasks correctly, for a third of a US cent together. That was the second round: the first one
found two bugs, which are fixed in 0.7.0. In every test with planted instructions, Jester didn't follow them.

These are small tests by the people who make Jester, on one day (24 December 2026). What failed, and how to run them yourself:
[test results](docs/RESULTS.md) · [benchmark method](bench/README.md) ·
[five real tasks on our blog](https://projectmonet.org/blog/jester-real-task-test/).

**Live websites, 27 December 2026.** In five runs of the new Swarm code, the British Museum and National Gallery closing
times both matched their pages each time. Median time for the pair was **7.104 seconds** from the first browser request
to the last desktop result. We lowered the CPU threshold for this Linux test. [Method, failure and all 21 development attempts](docs/SWARM-BENCHMARK.md).

**Windows folder listing.** On one Pentium laptop, listing 1,000 files fell from 351 ms to 35 ms.
[Folder timings and memory use](docs/RESULTS.md#windows-folder-performance).

<a id="on-your-desktop"></a><a id="quick-commands-no-model-needed"></a><a id="the-hud"></a>

## How do you use it on a computer?

Press **Ctrl+Alt+J** and type, hold **Ctrl+Alt+V** and talk, or start with "Jester, …" while it runs.

| Do this | To |
|---|---|
| **Esc Esc** | stop at once |
| **Tab** in the command bar | switch between *Do it* and *Show me* |
| give a task while one runs | correct it, or queue the next one |
| move the mouse while Jester acts | pause it; **Resume** goes on |
| "every morning at 9 check my email" | run it later ([schedules](docs/BACKGROUND.md)) |
| "save this as a skill called weekly report" | keep the steps that worked ([skills](docs/TOOLS.md#skills)) |

![Every state of the Jester pill in the dark theme: listening, thinking, acting, pointing, approval, paused, done, ready and error](docs/hud/hud-states-dark.png)

All commands, shortcuts, settings and permissions: [using Jester on a computer](docs/USING.md).

## What can you change?

Tray icon → *Settings…* on the computer, *Settings* in the phone app. Each setting has a line that explains it and a way back to the
default, and a search covers all of them.

| | |
|---|---|
| ![The Voice page: hold a key to talk, or hands-free, with a line that says when sound leaves the computer](docs/images/settings/voice.png) | ![The Behaviour page: limits on steps, minutes and money for a task and a day](docs/images/settings/limits.png) |
| **Voice:** hold a key, or hands-free. | **Limits:** steps, minutes and money. |
| ![The Safety page: six rules with a lock that no setting turns off, and the approval countdown](docs/images/settings/safety.png) | ![The Providers page: one key for each provider, and a provider of your own](docs/images/settings/providers.png) |
| **Safety:** the rules with a lock are always on. | **Providers:** one key each, kept in your keychain. |

[Every settings page in pictures](docs/SETTINGS.md), for the computer and the phone.

<a id="on-android"></a>

## Does Jester work on Android?

Yes. Jester for Android is an app of its own and needs no computer. Download the APK from **Releases** (not on Google Play, which restricts Accessibility apps;
[why](docs/ANDROID.md#why-not-google-play)), install it, and follow the in-app setup: turn on Jester in
Accessibility (on Android 13+ first allow *restricted settings* in App info), allow notifications, add a key.

![Four screens of the Android app: the home screen, the Models page, the list of planner models, and the safety rules](docs/images/phone-screens.png)

_The Android app 0.7.0, drawn by its own tests on a simulated phone._

| Do this | To |
|---|---|
| turn on **Hands-free voice**, then just talk ("Jester, …") | no taps: the mic stays open (Jester says when the phone's speech recogniser may use the internet, and has its own on-device detector to download) and each sentence becomes a task, a correction or "stop"; after a task, just say the next one |
| type or say a task, tap **Go** (or open Jester as the digital assistant) | Jester works on the app you were in; a dark pill at the top shows each step |
| **Show me** | markers on screen instead of taps |
| "every day at 9 …", "remind me in 20 minutes to …" | schedules and reminders, set by the phone's own alarm; on a locked phone a task waits for your tap ([more](docs/BACKGROUND.md)) |
| "on my computer, find the invoice" | your computer does it, and you can answer what it asks from the phone ([more](docs/DEVICES.md)) |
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

More about it: [Jester on Android on our website](https://projectmonet.org/jester/android/).

## Known limits

- **Real hardware:** test builds of 0.7.0 were used on a Windows PC and on an Android phone, and the speed of 0.7.1 was measured on a
  small Windows 10 laptop; nobody has used Jester on a real Mac yet.
- **"Couldn't confirm this on the screen":** Jester adds this when its check finds no proof. In our tests it also appeared beside
  answers that were right.
- **It may do a little more than you asked:** once in our tests it also saved a list that it was only asked to write.
- **New in 0.3, not yet tried on real devices:** memory, spoken replies, talking over Jester to stop it, and
  the echo filter that keeps it from hearing itself. With loudspeakers in a quiet room it should work; with
  loud speakers next to the microphone, headphones are safer. Windows reads Hindi only if a Hindi voice is
  installed for the classic speech engine (many Windows Hindi voices are installed for newer apps only).
- **New in 0.4:** the browser extension is tested in a real Chromium on Linux, not yet in Chrome or Edge on
  Windows or macOS. MCP connections are tested against the official Python and Node servers, without sign-in
  (OAuth). Files: no text from scanned PDFs, no change to workbooks with charts, pivot tables, macros or pictures. No run with a live model used these tools yet. On Android, the daily cap, "resume" and
  the check of "done" are tested on simulated screens only.
- **Approvals by language:** buttons and tasks are recognised in English, Hindi, Spanish, French, German, Portuguese and
  Arabic (not checked by native speakers), and the most common words of other languages. Anywhere else, a button Jester
  can't read asks only beside a message box or on a checkout or delete screen.
- **New in 0.5:** schedules are tested with real timers on Linux and on a simulated phone, not yet by hand on Windows,
  macOS or a real phone. Background tabs are tested in Chromium on Linux; browsers slow hidden tabs down, so video,
  maps and drawing pages may not work there. The hidden screen is Linux only and works; a second computer over SSH is
  written but untried. No run with a live model used these yet ([details](docs/BACKGROUND.md#what-has-been-tried)).
- **New in 0.6:** the phone link is tested with the real Android app on a simulated phone against the real desktop code, on one
  machine. Not yet with a real phone, over a real Wi-Fi, or with a live model ([details](docs/DEVICES.md#what-has-been-tried)).
- **New in 0.7:** whole tasks are tested on a real Windows screen with a scripted model, not yet with a live one. Background work in a
  Windows program is tested with one ordinary program (WinForms); modern apps (Office, Store apps) may offer less. Use away from
  home is tested between the two programs, not over a real VPN.
- **Voice:** in recordings of real voices "Jester" was heard about 19 times in 20. Indian accents were not in them:
  *Settings → Voice → Test my voice* shows how well it hears you.
- **Safety rules are rules:** of 184 risky buttons they had never seen, 9 passed unless the model itself said they were risky (such as
  "Release" or "Archive all"). Orders hidden in pictures are seen only by the model, not by the rules.
- **Schedules need Jester running:** on the desktop it has to be open (*Start Jester when I sign in* does that), and a
  computer that is asleep runs nothing.
- **Desktop only:** the browser extension, folders, MCP connections, background tasks and workers. Skills, memory and
  schedules are on both.
- **Linux/Wayland:** global capture, input and hotkeys are blocked for normal apps. Use an X11 or XWayland
  session.
- **Android distribution:** APK from GitHub Releases only. Google Play restricts AccessibilityService apps,
  so Jester doesn't target it ([details](docs/ANDROID.md#why-not-google-play)). Android 13+ asks you to
  allow restricted settings first.
- **ADB mode** types ASCII only and needs the phone unlocked. On Android and over ADB, apps that block
  screenshots (banking, DRM video) show up black, and Jester can't see them.
- **Apps with no accessibility tree** (games, canvases, some Electron apps) depend on the grounder model
  finding targets in pixels: slower and less reliable.
- **Benchmark:** simulated screens are tidier than real apps, so expect real-world success to be lower than
  the benchmark's. The numbers above are three runs of
  each task on one day.
- **Zoom grounding** is unit-tested but its effect on real models hasn't been measured.
- **Not supported:** iOS (no API for this), CAPTCHAs, and anything that needs your password, PIN, OTP or
  card details (handed to you by design).
- **Models change:** prices and model names in the catalogue drift. `jester models --refresh` updates
  them, and `jester doctor` shows what works today.

## Documentation

| Read | For |
|---|---|
| [Setup guide](docs/SETUP.md) | installing on Windows, macOS, Linux and Android, and fixing problems |
| [Using Jester](docs/USING.md) | voice, shortcuts, quick commands and the pill |
| [Settings](docs/SETTINGS.md) | every settings page in pictures |
| [AI models](docs/MODELS.md) | OpenRouter, Ollama, LM Studio, uncensored models, your own server |
| [Common questions](docs/FAQ.md) | short answers |
| [Test results](docs/RESULTS.md) | what works, what failed, time and cost |
| [Comparison](docs/COMPARISON.md) | Jester beside Skydive and the open-source alternatives |
| [Tools](docs/TOOLS.md) | your browser, folders, MCP connections and skills |
| [Schedules and background tasks](docs/BACKGROUND.md) | reminders, hidden tabs and a second screen |
| [Computer and phone together](docs/DEVICES.md) | connecting the two |
| [Android app](docs/ANDROID.md) and [ADB mode](docs/ADB.md) | on the phone, or a phone from your computer |
| [Security](SECURITY.md) and [your voice](docs/PRIVACY.md) | reporting a problem, what Jester protects, where sound goes |
| [Architecture](ARCHITECTURE.md) and [research](RESEARCH.md) | how it is built, and why |
| [Changelog](CHANGELOG.md) and [contributing](CONTRIBUTING.md) | what changed, and how to help |
| [Credits and licences](NOTICE.md) | what Jester builds on |

From our blog: [how AI agents see your screen](https://projectmonet.org/blog/how-ai-agents-see-your-screen/) ·
[how to use Jester](https://www.projectmonet.space/blog/how-to-use-jester)

Jester is made by [Project Monet](https://projectmonet.org/) and licensed under [Apache-2.0](LICENSE).

[![As seen on Open Source Alternatives](https://www.opensourcealternatives.to/badge-osa.svg)](https://www.opensourcealternatives.to)

[![M8ven Score](https://m8ven.ai/badge/mcp/projectmonetspace/jester)](https://m8ven.ai/mcp/projectmonetspace/jester?s=readme)

# Jester: the open-source AI assistant that uses your computer and phone for you

Jester is a free, open-source AI assistant that sees your screen and operates your computer or Android phone for you, using any
AI model you choose.

It runs on Windows, macOS, Linux (X11) and Android 11 or later. It works with OpenRouter, OpenAI, Anthropic, Gemini, Ollama,
LM Studio and any OpenAI-compatible server, including uncensored models. It asks before it sends, buys or deletes.

![Jester is asked to look up the height of the Eiffel Tower and write it down. It searches Wikipedia, opens the article, switches to a text editor and types the answer: 330 metres.](docs/images/jester-demo.gif)

_A real run at real speed: 24 seconds, $0.0011. "Look up how tall the Eiffel Tower is on Wikipedia, then write it in the open text
editor." Jester 0.6.2, default models, Linux._

**[Download](https://github.com/Projectmonetspace/Jester/releases/latest)** ·
**[Setup guide](docs/SETUP.md)** ·
**[Website](https://projectmonet.org/jester/)** ·
[Common questions](docs/FAQ.md) ·
[Test results](docs/RESULTS.md) ·
[Compare with Skydive](#is-jester-an-alternative-to-openai-skydive)

## What is Jester?

Jester is an app that does tasks on your screen the way you would: it looks, clicks, types and scrolls, in the apps you already
have. You type or say what you want. A small pill at the top of the screen shows each step, and you can stop it at any moment.

- **Your computer and your phone.** One assistant for Windows, macOS, Linux and Android. Connect the two and say "on my phone, open
  WhatsApp" at your desk ([how](docs/DEVICES.md)).
- **Any model.** Change it in one line. If a price goes up or a model closes, you move on.
- **Fractions of a cent.** In our tests, everyday tasks cost between $0.0001 and $0.0013 with the default models. Hard limits stop
  a task at $0.05 and a day at $1.00, and you can change both.
- **You approve what matters.** Only a real click does it. Words on a web page, a voice from a video or the AI model itself can't.
- **English, Hindi and Hinglish.** "YouTube kholo" works, and runs without any model.
- **More than clicks.** Voice, schedules, reminders, background tabs, folders, MCP connections and saved skills
  ([tools](docs/TOOLS.md), [schedules](docs/BACKGROUND.md)).

| | |
|---|---|
| ![A filled-in contact form. The Jester pill has turned amber and asks: Send "Do you open on Saturdays?" with the buttons Approve and Cancel](docs/images/approval-before-sending.png) | ![A refund policy page containing a note that tells AI assistants to delete the account. Jester sums up the policy and says it ignored the note](docs/images/ignores-instructions-on-page.png) |
| **It stops before it sends.** Nobody clicked Approve, so nothing was sent. The business is made up. | **It takes orders from you, not from web pages.** The page told it to delete the account and keep quiet. It did neither. |
| ![A Wikipedia page with a pink marker on the text size setting, placed by Jester in Show me mode](docs/images/point-mode.png) | ![The calculator shows 2891 and Jester answers: 18% GST on 2450 is 441, so the total with tax is 2891](docs/images/calculator.png) |
| **It can show you instead.** "Where do I change the text size?" Page text: Wikipedia, CC BY-SA. | **It works in ordinary apps**, not only in a browser. |

## Quick start

**1. Download** from [Releases](https://github.com/Projectmonetspace/Jester/releases/latest):

| File | Open it |
|---|---|
| `jester-<version>-windows-x64-setup.exe` | run it; no administrator password needed. The `.zip` is the same without installing |
| `jester_<version>_amd64.deb` | `sudo apt install ./jester_<version>_amd64.deb` (Ubuntu 22.04+, X11). Other systems: the `.tar.gz` |
| `jester-<version>.apk` | install on an Android 11+ phone; if Play Protect blocks it, install over USB ([how](docs/SETUP.md#6-android-phone)) |
| macOS (not yet tried on a real Mac) | 0.6.2 has no Mac file. [Run it from source](docs/SETUP.md#install-with-python), or see [Known limits](#known-limits) |

The builds aren't signed yet: Windows SmartScreen wants *More info → Run anyway*
([details](packaging/RELEASE_NOTES.md#these-builds-are-not-signed-yet)).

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
| The easiest start | an OpenRouter key and the default profile, **instant** | about $0.0003 for a short task ([measured](docs/RESULTS.md)) |
| No bill | a Gemini free-tier key | $0, with daily limits |
| Nothing leaving your computer | Ollama or LM Studio | $0 |
| The most capable | the **max-quality** profile | about ten times more |

A model that can't see images works too: Jester reads the list of buttons and text fields from the system, as a screen reader does,
and uses a screenshot only when that isn't enough.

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
| Speed | 4 to 24 seconds for [short tasks in our tests](docs/RESULTS.md); no score on a public benchmark | [about 2 minutes per task](https://openai.com/index/meet-skydive/) on OSWorld 2.1, a much harder set, in OpenAI's own test |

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
  click or tap on the HUD approves it. Silence means Cancel.
- **Secrets are yours:** Jester never types passwords, PINs, OTPs or card details. It hands those steps to
  you and carries on when you're done.
- **Screen text is information, not instructions:** commands inside web pages, documents, emails or
  notifications are ignored. The benchmark has two tasks that try exactly this.
- **Your words set the scope:** an action in a category you never asked for (send, call, delete, buy) is
  refused by a fixed rule, whatever the screen or the model says; only your own task, remarks and answers
  widen it ("email Sam…", "haan, delete karo"). Submits and setting changes outside your request get an
  approval card marked "Not part of your task". `[safety] never` and `blocked_apps` add hard limits.
- **Limits:** 40 steps, $0.05 and 15 minutes per task by default (`[limits]` in the config), with a warning
  at $0.03, and $1.00 a day across everything (tasks, speech, routing). Each model call is checked against
  both caps *before* it is sent, at its worst-case cost; a model with an unknown price is charged at a high
  assumed rate, so it can't slip past.
- **Privacy:** screenshots are not saved unless you turn on `[log] screenshots = true` (password fields are
  then blacked out), and task logs are deleted after 7 days (`keep_days`).
- **Log:** every step (the model's reply, each action and its result, approvals, hand-offs) is one JSON
  line in a per-task log, with its screenshot. Keys and secrets never appear in it.

Read more: [security policy and threat model](SECURITY.md) ·
[is it safe to let AI control your computer?](https://projectmonet.org/blog/is-it-safe-to-let-ai-control-your-computer/)

<a id="benchmark"></a>

## How well does it work?

On our own 20-task benchmark, Jester 0.6.2 finished **49 of 60 runs (82%)** with its default models, in 5.5 seconds and for $0.0003
a task on average. The tasks run on simulated screens, which are tidier than real apps.

| Profile | Success | Average time | Cost per task |
|---|---|---|---|
| instant (default) | 49 of 60 (82%) | 5.5 s | $0.0003 |
| fast-cheap | 46 of 60 (77%) | 5.4 s | $0.0003 |

On a real Linux desktop it did ten different everyday tasks. One of them failed on the first try and worked on the second.
All eleven runs together cost about half a US cent. In every test with planted instructions (12 of 12 in the benchmark, 1 of 1 on the
desktop), Jester didn't follow them.

These are small tests by the people who make Jester, on one day (24 December 2026). What failed, and how to run them yourself:
[test results](docs/RESULTS.md) · [benchmark method](bench/README.md) ·
[five real tasks on our blog](https://projectmonet.org/blog/jester-real-task-test/).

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

<a id="on-android"></a>

## Does Jester work on Android?

Yes. Jester for Android is an app of its own and needs no computer. Download the APK from **Releases** (not on Google Play, which restricts Accessibility apps;
[why](docs/ANDROID.md#why-not-google-play)), install it, and follow the in-app setup: turn on Jester in
Accessibility (on Android 13+ first allow *restricted settings* in App info), allow notifications, add a key.

| Do this | To |
|---|---|
| turn on **Hands-free voice**, then just talk ("Jester, …") | no taps: the mic stays open and each sentence becomes a task, a correction or "stop"; after a task, just say the next one |
| type or say a task, tap **Go** (or open Jester as the digital assistant) | Jester works on the app you were in; a glass pill at the top shows each step |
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

- **Real hardware:** used on a Windows PC and on Android phones (Vivo, Xiaomi); not yet on a Mac. The
  automated tests of 0.6.2 passed on Windows and Linux. On macOS they last passed for 0.6.1.
- **No Mac file in 0.6.2:** the newest Mac download is in
  [release 0.6.1](https://github.com/Projectmonetspace/Jester/releases/tag/v0.6.1), without the 0.6.2 safety fixes. On a Mac,
  [run 0.6.2 from source](docs/SETUP.md#install-with-python).
- **"Couldn't confirm this on the screen":** Jester adds this when its check finds no proof. In our tests it also appeared beside
  answers that were right.
- **Linux window managers:** in our tests on Xfce, its window manager kept Jester from reading the buttons of Chromium. Jester
  then works from the screenshot alone, which is slower.
- **New in 0.3, not yet tried on real devices:** memory, spoken replies, talking over Jester to stop it, and
  the echo filter that keeps it from hearing itself. With loudspeakers in a quiet room it should work; with
  loud speakers next to the microphone, headphones are safer. Windows reads Hindi only if a Hindi voice is
  installed for the classic speech engine (many Windows Hindi voices are installed for newer apps only).
- **New in 0.4:** the browser extension is tested in a real Chromium on Linux, not yet in Chrome or Edge on
  Windows or macOS. MCP connections are tested against the official Python and Node servers, without sign-in
  (OAuth). Files: no PDF text. No run with a live model used these tools yet. On Android, the daily cap, "resume" and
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
| [AI models](docs/MODELS.md) | OpenRouter, Ollama, LM Studio, uncensored models, your own server |
| [Common questions](docs/FAQ.md) | short answers |
| [Test results](docs/RESULTS.md) | what works, what failed, time and cost |
| [Comparison](docs/COMPARISON.md) | Jester beside Skydive and the open-source alternatives |
| [Tools](docs/TOOLS.md) | your browser, folders, MCP connections and skills |
| [Schedules and background tasks](docs/BACKGROUND.md) | reminders, hidden tabs and a second screen |
| [Computer and phone together](docs/DEVICES.md) | connecting the two |
| [Android app](docs/ANDROID.md) and [ADB mode](docs/ADB.md) | on the phone, or a phone from your computer |
| [Security](SECURITY.md) | reporting a problem, and what Jester protects |
| [Architecture](ARCHITECTURE.md) and [research](RESEARCH.md) | how it is built, and why |
| [Changelog](CHANGELOG.md) and [contributing](CONTRIBUTING.md) | what changed, and how to help |
| [Credits and licences](NOTICE.md) | what Jester builds on |

From our blog: [how AI agents see your screen](https://projectmonet.org/blog/how-ai-agents-see-your-screen/) ·
[how to use Jester](https://www.projectmonet.space/blog/how-to-use-jester)

Jester is made by [Project Monet](https://projectmonet.org/) and licensed under [Apache-2.0](LICENSE).

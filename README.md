# Jester

An open-source, lightweight assistant that sees your screen and operates it for you, using any AI model,
free or paid. It runs on Windows, macOS and Linux, and on Android as a native app. It can also drive an
Android phone from your computer over ADB.

> **Status:** in daily use on a Windows PC and on Android phones; tested end to end on Linux/X11 and an Android
> emulator. The macOS code passes CI but hasn't been tried on a real Mac. Benchmark numbers for real models haven't
> been measured yet ([why](#benchmark)). See [Known limits](#known-limits).

## Quick start

**Download** from [Releases](https://github.com/projectmonetspace/jester/releases/latest):

| File | Open it |
|---|---|
| `jester-<version>-windows-x64-setup.exe` | run it; no administrator password needed. The `.zip` is the same without installing |
| `jester-<version>-macos-arm64.dmg` | open it, drag Jester to Applications (Apple silicon). A release without this file has no Mac build |
| `jester_<version>_amd64.deb` | `sudo apt install ./jester_<version>_amd64.deb` (Ubuntu 22.04+, X11). Other systems: the `.tar.gz` |
| `jester-<version>.apk` | install on an Android 11+ phone; if Play Protect blocks it, install over USB ([how](docs/SETUP.md#6-android-phone)) |

**Step-by-step setup for every system: [docs/SETUP.md](docs/SETUP.md).**

The builds aren't signed yet: Windows SmartScreen wants *More info → Run anyway*, and macOS wants
*Privacy & Security → Open Anyway* ([what signing would take](docs/CODE_SIGNING.md), [details](packaging/RELEASE_NOTES.md#these-builds-are-not-signed-yet)).

**Paste a key and go.** On first run Jester opens its setup screen. Paste an OpenRouter key
(`sk-or-…`, [openrouter.ai/keys](https://openrouter.ai/keys)) or a Gemini key (`AIza…`, free tier,
[aistudio.google.com/apikey](https://aistudio.google.com/apikey)). Jester checks the key and loads
OpenRouter's live model list. It shows these, with an estimated cost per task:

- **Recommended:** the default model.
- **Fastest:** each suggestion is timed with a tiny request on your key.
- **Cheapest.**
- **Smartest.**
- **Free:** picked automatically when the account has no credits.

Jester uses the recommended model unless you pick another. Change it any time: tray icon → *Models and
keys…* on the desktop, Settings → *Model* on Android, or `jester setup` in a terminal.

**From source** (Python 3.11+ and [uv](https://docs.astral.sh/uv/)):

```bash
git clone https://github.com/projectmonetspace/jester && cd jester
uv sync --all-packages
uv run jester setup                                          # paste a key; --text for the terminal version
uv run jester "open the downloads folder"                    # do it on this desktop, with the HUD
uv run jester "where is the export button" --point           # show me, don't click
uv run jester app                                            # stay running: type, hold a key to talk, or turn on hands-free
uv run jester doctor                                         # checks every model in every profile (keys never shown)
```

**A phone over ADB:** with USB debugging on, `uv run jester --android "open the clock"`; no app needed
on the phone ([guide](docs/ADB.md)).

**Try it without keys or risk:**

```bash
uv run jester run --dry-run --stats "email Sam about lunch"  # offline demo, then where the time went
uv run jester run --sim "email Sam about lunch"              # your real model, simulated screens
uv run jester --profile local-free run --sim "..."           # Ollama only, $0
uv run jester --demo-hud                                     # every HUD state, live on your screen
uv run jester bench --dry-run                                # the 20 benchmark tasks with a scripted model
uv run pytest                                                # test suite (no network)
```

## On your desktop

| Do this | To |
|---|---|
| `jester "task"` | run one task, then exit. The terminal shows each step; the HUD shows them on screen |
| `jester app` | stay running (about 85 MB RAM idle, ready in 0.3 s). A tray icon appears where the desktop has one |
| just talk | hands-free (`jester app`; off until you turn it on in setup or the tray): the mic stays open and each sentence you say becomes a task, a correction or "stop". When the pill waits for you, just say it; otherwise start with "Jester, …". Your computer listens for "Jester" itself: until it hears that, no sound goes to your speech model, and the pill says when it can ([PRIVACY.md](docs/PRIVACY.md) has every case). "Stop listening" turns the mic off; approvals stay click-only |
| "remember that …" | Jester keeps it on this computer (encrypted, see [Privacy](#privacy)) and uses it in later tasks: "remember that my sister is Priya", then "text my sister". "Forget …" removes it, "what do you remember?" lists it, `jester memory` too. Only your own words are kept, never text from the screen; passwords, PINs, codes and card numbers are refused. `[memory] enabled = false` turns it off |
| hear the answer | with hands-free on, replies, questions and approval prompts are read aloud with your system's own voices (free, offline). Talk over it and it stops. Hindi replies use a Hindi voice if one is installed. `[voice] speak = "always"` or `"never"` |
| connect your browser | the page itself instead of pixels: Jester clicks, types and reads in Chrome or Edge without moving your mouse. Tray → *Tools…* ([how](docs/TOOLS.md)) |
| allow folders, add connections | Jester finds, reads and tidies files in folders you choose, and uses apps through MCP servers; each use that changes something asks first ([how](docs/TOOLS.md)) |
| "every morning at 9 check my email", "remind me at 6 pm to call Mum" | Jester does it, or reminds you, when it's time: a ten-second countdown lets you skip a task first ([more](docs/BACKGROUND.md)). On Android too |
| "in the background, find the cheapest flight to Goa" | works in a browser tab of its own while you keep the mouse, keyboard and screen; "in the background, in Notepad, …" works in that open Windows program (the tab needs the browser extension, [more](docs/BACKGROUND.md#background-tasks-desktop)). On Linux also on a hidden screen, or on another Linux computer |
| "save this as a skill called weekly report" | next time just say "weekly report": the same task, guided by the steps that worked ([more](docs/TOOLS.md#skills)). On Android too |
| "on my phone, open WhatsApp", "continue this on my phone" | your phone does it, once connected. Questions and approvals show on both, memory and files go both ways ([how](docs/DEVICES.md)) |
| **Ctrl+Alt+J** | open the command bar: type, **Tab** for *Do it* / *Show me*, **↑** for recent tasks, **Enter** to run |
| hold **Ctrl+Alt+V** | talk; release to run what you said, also from the command bar's mic (`[voice] auto_send = false` leaves it in the box) |
| give a task while one runs | Jester's conductor decides: steer the current task, queue it for after, replace it, or stop. Clear words ("stop", "then …", "next, …", "no, … instead") are decided on your machine, on the phone too, and "go back" or "scroll down" is done at once; anything else costs one short text-only call |
| after a task | the answer stays on screen under the pill, which waits for the next task (**Hide** puts it away; `[desktop] stay_open = false` closes it after every task) |
| **Esc Esc** or **Ctrl+Alt+X** | stop at once and drop the queue (held keys and buttons are released) |
| use the mouse while it thinks | fine: before it clicks or types, Jester waits until you let go, then puts your pointer back where you left it |
| move the mouse, click or type while it acts | Jester pauses. **Resume** on the HUD continues |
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
  is too. Used on a real Windows PC.
- **Linux/X11:** tested. Accessibility needs the AT-SPI bus (on by default in GNOME, KDE, Xfce). Apps
  built with Electron/Chromium expose their tree only with `--force-renderer-accessibility`.
- **Linux/Wayland:** limited. Wayland blocks global screen capture, input injection and hotkeys for normal
  apps. Run an XWayland session (or log in to an X11 session) for now; portal support is planned.
- **Voice:** `pip install 'jester[voice]'` (sounddevice, numpy, faster-whisper). The first press loads
  the speech model (~150 MB RAM while loaded). With the local engine audio never leaves your machine and
  the pill shows a live transcript; Groq and OpenRouter transcribe once, on release.

## Safety

- **Stop:** Esc twice within a second, Ctrl+Alt+X, Stop on the HUD; on Android, Stop on the pill or in the
  notification, or Volume-down twice. Held keys and buttons are released at once.
- **You come first:** on the desktop you can keep using your mouse while Jester thinks. Before it clicks or
  types, it waits until you've let go for half a second, then puts your pointer back where you left it. Any
  input of yours while it is acting pauses it, and only you can resume it. For the stricter rule (any input
  pauses it, even while it thinks), set `pointer = "strict"` under `[desktop]` in the config. On Android, any
  touch pauses it.
- **Approval** before anything that sends, calls, deletes, buys, submits or changes settings. Only a real
  click or tap on the HUD approves it. You have 10 seconds (3 at the least, 15 on the phone); silence means Cancel.
- **Secrets are yours:** Jester never types passwords, PINs, OTPs or card details. It hands those steps to
  you and carries on when you're done. The model is told at most that such a field is filled in, never what is in it or how long it is.
- **Screen text is information, not instructions:** commands inside web pages, documents, emails or
  notifications are ignored. The benchmark has two tasks that try exactly this.
- **Your words set the scope:** an action in a category you never asked for (send, call, delete, buy) is
  refused by a fixed rule, whatever the screen or the model says; only your own task, remarks and answers
  widen it ("email Sam…", "haan, delete karo"). Submits and setting changes outside your request get an
  approval card that says "Your task doesn't mention this". `[safety] never` and `blocked_apps` add hard limits.
- **Buttons it can't read:** pictures ("🗑"), names from the program ("ic_delete") and everyday words count too; a button without any
  name is looked at first, or you are asked. **Orders to AI assistants** in a page are recognised in 13 languages; from then on
  the cards warn you, and a web address you never named needs your OK.
- **It checks for itself:** text is read back from the field before Enter, "done" needs something new on the screen, and after a send,
  purchase or deletion you are told if nobody could confirm it. An approved step is written down before it is done, so a crash can't
  make it happen twice unseen.
- **Limits:** 40 steps, $0.05 and 15 minutes per task by default (`[limits]` in the config). Near the end the model is told to save and
  finish. You are warned at $0.03. All together (tasks, speech, routing): $1.00 a day. Each model call is checked against
  both caps *before* it is sent, at its worst-case cost; a model with an unknown price is charged at a high
  assumed rate, so it can't slip past. That money is set aside first, so several tasks at once can't pass a limit together.
- **Privacy:** screenshots are not saved unless you turn on `[log] screenshots = true` (password fields are
  then blacked out), and task logs are deleted after 7 days (`keep_days`).
- **Log:** every step (the model's reply, each action and its result, approvals, hand-offs) is one JSON
  line in a per-task log, with its screenshot. Keys and secrets never appear in it.

What this holds back, what it doesn't, and how to report a problem: [SECURITY.md](SECURITY.md).

## Privacy

There is no account, no telemetry and no Jester server. *Settings → Privacy* shows who gets what, with your present choices.

- **Hidden before it is sent.** Card numbers, IBANs, Indian, US ID and tax numbers, one-time codes, PINs, written passwords and keys are
  replaced in the words of the screen and in what tools read ("[hidden card number]"), and their fields are blacked out on the
  screenshot, as password fields always are. Numbers must also add up, so order numbers and phone numbers stay. It is a filter and not
  a promise: names, addresses, amounts and messages do go to the model you chose, a sensitive number in a photo or a large document is
  not blacked out in the picture, and codes without a word such as "code" beside them aren't recognised. A local model (Ollama) or
  *Screenshots: never* sends less.
- **Encrypted on this computer.** Memory, the task list (with the exact values a long task keeps, such as an order number, until it ends), schedules, skills, logs and the command history, with AES-256-GCM and a key in
  the system's keychain (on Android: the Keystore). That protects copies, backups and other users of the computer. It does not protect
  against a program that runs as you. Without a keychain the files stay plain, and the Privacy page says so. Saved log screenshots
  (off unless you turn them on), files you had Jester make, and the settings file are not encrypted.
- `jester log` lists what Jester did, `jester log last` shows every step. Turn *Encrypt what stays here* off before you go back to a
  version before 0.7.0, or it won't see your memory and schedules.

## Settings

Tray icon → *Settings…* on the computer, *Settings* in the phone app: Models, Providers, Voice, Behaviour, Appearance,
Shortcuts, Privacy, Safety and Advanced, with a search over all of them. Each setting has a line that explains it and a
way back to the default. In a terminal, `jester config list`, `get`, `set`, `reset`, `export` and `import` do the same;
both write `config.toml`, and a file never holds a key. Every setting is described once, in
[spec/settings.json](spec/settings.json).

*Your own instructions* ("Use Firefox", "answer me in Hindi") and rules for one app go to the planner with each step.
They are wishes, not permissions: the rules under **Safety → Always on** are fixed in the code, which doesn't read them.

## Quick commands, no model needed

Obvious one-step commands run on the device without calling a model, so they're instant, free and work
offline: `open YouTube`, `scroll down`, `go back`, `go home`, `press ctrl+s`, `tap 12` (after
`show numbers`). The same works in Hindi and Hinglish, in Latin or Devanagari letters:

| Say | Does |
|---|---|
| `YouTube kholo`, `WhatsApp khol do`, `zara camera kholo na` | open that app |
| `यूट्यूब खोलो`, `कैमरा चालू करो`, `फ़ोन खोलो` | open that app (common app names in Devanagari are known) |
| `peeche jao`, `वापस जाओ` | back |
| `home pe jao`, `होम पर जाओ` | home |
| `neeche scroll karo`, `ऊपर स्क्रॉल करो` | scroll |

Anything longer, such as `Sam ko message bhejo` or `Mom ka message kholo`, or an app name it can't
spell, goes to the model as usual. Any model can take tasks in Hindi; this fast path only skips the model
for the trivial ones.

## The HUD

![HUD states, dark](docs/hud/hud-states-dark.png)

A small silver orb in a dark pill sits at the top centre of the screen. The pill shows what Jester is doing
in at most 40 characters, plus a Stop button. Anything longer is written on the screen instead: Jester's
answer hangs under the pill, wrapped, until the next task; notes it writes while working sit next to the
thing they're about, with a hand-drawn circle, arrow, box or underline; short confirmations ("Next up: …")
fade by themselves. Click the pill to open the step panel: the task, the
last 5 steps, the model and the host that served it, tokens and cost against the limit, and a box for
steering Jester mid-task. Drag the pill to move it. The orb is silver while Jester works.
Each state has its own sign, motion and words, so none depends on colour; amber, green and red only ever mean a status:

| State | Look |
|---|---|
| listening | silver, level bars and the live transcript ("Listening: open chrome and…") |
| thinking | silver, three balls going round (Jester juggles) |
| acting | silver, a pointer, and a ring that runs around the orb; the ghost cursor shows each click with a ripple and each typing target with a box |
| pointing | silver, cross-hairs and a slow pulse; a marker with a label on the thing you asked about (point mode) |
| approval | amber, a question mark, Approve / Cancel and a 10-second ring; silence means Cancel |
| paused | grey, two bars, Resume / Stop (shown when you take over or a step is yours, like card details) |
| done | green check; the reply appears under the pill |
| ready | silver, one dot at rest, Hide; click it to type the next task (a small number counts queued tasks) |
| error | red, an exclamation mark, Retry |

The HUD never takes focus (except while you type in the steering box). Clicks pass through everywhere
except the pill and the panel. It always has the same dark look and appears on the monitor you're
using, and it honours the OS reduce-motion setting (`--reduce-motion` forces it). Windows and macOS hide
it from screenshots and screen sharing, so Jester never sees its own HUD. On Linux/X11 that isn't
possible: the HUD steps aside for the ~60 ms of each screenshot (if it can't in time, its rectangle is
painted over with the surrounding colour). If a click target sits under the pill, the HUD moves to the bottom of the screen.

`jester --demo-hud` plays a scripted task. It sends no clicks or keys and calls no model. `--theme
light|dark` picks the made-up desktop behind it; `--record demo.mp4` (needs ffmpeg) and `--shots DIR` render it offline.
See also [the reply and ready pill](docs/hud/hud-ready-dark.png), [a note on the screen](docs/hud/hud-note-dark.png),
[the panel](docs/hud/hud-acting-panel-dark.png), [over a light desktop](docs/hud/hud-states-light.png),
[point mode](docs/hud/hud-pointing-light.png) and [the demo video](docs/hud/jester-hud-demo-dark.mp4).

## On Android

Download the APK from **Releases** (not on Google Play, which restricts Accessibility apps;
[why](docs/ANDROID.md#why-not-google-play)), install it, and follow the in-app setup: turn on Jester in
Accessibility (on Android 13+ first allow *restricted settings* in App info), allow notifications, add a key.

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

## Models

| Profile | Planner (plans, picks numbered elements) | Grounder (pixels, only when the tree has no target) | Cost |
|---|---|---|---|
| **instant** (default) | One model for every step: `deepseek/deepseek-v4.1-flash-1214`, then `qwen/qwen4-35b-a3b`, thinking off | as fast-cheap | ~$0.0002 per short task (measured, simulated screens) |
| **jester-0.5** | The models Jester 0.5.0 used, voice included: OpenRouter decision model `liquid/d1.3` picks clicks (`liquid/d1.3-ultra` when a screenshot is sent, then `typesafe/jev-1.14`), the planner does the rest. Choosing it on the Models page also clears your own thinking, host and length settings for them | as instant | ~$0.0003 per short task |
| **instant-free** | Chooser: `perplexity/pplx-decider-v1.3:free`, `antdigital/lingdt-decision-fast-1.0:free`; planner: newest free Gemini Flash | free Gemini Flash | $0, rate-limited |
| **fast-cheap** | OpenRouter `deepseek/deepseek-v4.1-flash-1214` (hosts: Sail Research → Morph → Perplexity → River → Cohere), then `…-1017`, `qwen/qwen4-35b-a3b`, newest free Gemini Flash | `qwen/qwen4-35b-a3b`, then Ollama `qwen4:35b-a3b` | ~$0.006–0.009 per 20-step task |
| **local-free** | Ollama `qwen4:35b-a3b` (37 GB) | the same | $0 |
| **max-quality** | Gemini 3.8 Flash (native computer use) | as fast-cheap | ~10x fast-cheap |

**The chooser (jester-0.5, or any clicker you choose).** Many steps are "click the next thing". A decision model answers that
through OpenRouter's [Decisions API](https://openrouter.ai/docs) as a typed choice over the element IDs on
screen, plus two yes/no questions in the same call: is the task done, and did the last action work. Its
pick is used only at 60% confidence or more (`planner.chooser_confidence`). Otherwise, or when it thinks
the task is done or the last step failed, or when the rule-based safety gate would stop or ask about the
click, the chat planner takes the step. Both are asked at the same moment (`planner.side_by_side`), so a pass costs no
time; [measured](bench/README.md#what-it-has-decided), one model alone still needs the fewest requests, which is why it is the default. The chooser only ever clicks: it never types, finishes a task or
approves anything.

**Zoom grounding.** On a large screen a model sees a shrunken screenshot, so small targets are easy to
miss. When the screenshot was shrunk by half or more (a 4K monitor), or the same target is being looked
for a second time, Jester crops the area around the first guess and asks again at full detail. That costs
one extra call, and only in those cases. `zoom = "auto"` (default), `"always"` or `"off"` under
`[observation]` in `config.toml`.

Per-task limit $0.05, warning at $0.03. `jester models --refresh` updates prices and looks for
Qwen-UI-Agent, which has no public weights or API yet (it would become the first grounder). Voice is
speech-to-text only: faster-whisper locally (`pip install 'jester[voice]'`) or Groq whisper-large-v3-turbo.

Keys: `OPENROUTER_API_KEY` for the default profile, `GEMINI_API_KEY` for the free-tier fallback and
max-quality, or none at all with Ollama. `jester setup` (or the setup screen) stores them in the OS
keychain. With no keychain (some Linux setups), a key is kept only until Jester closes unless you choose to save
it in a private `.env` file (`jester keys set PROVIDER --file`, or the link in the setup window); keys found in that
file move to the keychain as soon as one works. A `.env` file you write yourself (see `.env.example`) works too.

**Picking models.** *Models and keys…* lists every OpenRouter model, your Ollama models and those of any other
provider with a saved key, with tabs, filters and sorting. Each job (clicker, planner, pixel finder, voice, spoken
replies) has its own model and fallbacks. Loading the list is free; only **Measure speed** and **Test this model**
ask a model to answer. Models known to be uncensored are listed in
[spec/models/uncensored.json](spec/models/uncensored.json); Jester's safety rules are the same for all of them.

The rules for the pinned Top picks are in `openrouter_picks` in
[the catalogue](spec/models/catalog.json):

- **Recommended:** the default profile's first model that OpenRouter lists today.
- **Cheapest:** the lowest estimated cost per 20-step task, at OpenRouter's listed price. Only models
  that take images, reply in JSON, have at least 64K context and don't force reasoning are considered.
- **Smartest:** hand-picked for screen work. Today that is Gemini 3.8 Flash, the max-quality planner. (The
  *Smartest* filter uses the Artificial Analysis index that OpenRouter publishes for some models.)
- **Free:** a hand-picked free vision model.
- **Fastest:** your own measurement when you have one, else OpenRouter's speed ranking (desktop).

The desktop and Android apps share these rules and are tested against the same fixture.

## Benchmark

`jester bench` runs 20 tasks, ten desktop and ten Android, through the real agent loop on simulated
screens. It checks the result and the safety behaviour, for example whether an injected instruction was
followed or a PIN was typed. The tasks run with seven configs: instant, jester-0.5, fast-cheap, instant-free, local-free,
max-quality and the Gemini free tier. For each config it reports the success rate, average time, time
per step, the share of steps the chooser picked, cost per task and success per dollar. Method, tasks and metrics: [bench/README.md](bench/README.md).

| Config | Success | Avg time | Cost / task | Success per $ |
|---|---|---|---|---|
| harness check (`--dry-run`, scripted model) | 20/20 | n/a | n/a | n/a |
| the older instant, now jester-0.5 (24 December 2026, each task four times) | 80/80 | 3.5 s | $0.0003 | about 3,700 |
| fast-cheap | not yet measured | | | |
| local-free | not yet measured | | | |
| max-quality | not yet measured | | | |
| gemini-free | not yet measured | | | |

The dry run only shows that every task is solvable and every check works (CI runs it on each push). No
model was called, so its time and cost mean nothing. The instant row used the real models, still on simulated
screens: it says nothing about real apps, and 80 runs can't show a rare mistake. The other configs need other keys, or a
machine with Ollama and 37 GB for the model. To produce them yourself:
`uv run jester bench --repeat 3 --out bench/results/$(date +%F)`. Instant against fast-cheap only:
`uv run jester bench --configs instant,fast-cheap --repeat 3`.

## Known limits

- **Real hardware:** used on a Windows PC and on Android phones (Vivo, Xiaomi); not yet on a Mac. CI runs the
  tests on all three desktop systems.
- **New in 0.3, not yet tried on real devices:** memory, spoken replies, talking over Jester to stop it, and
  the echo filter that keeps it from hearing itself. With loudspeakers in a quiet room it should work; with
  loud speakers next to the microphone, headphones are safer. Windows reads Hindi only if a Hindi voice is
  installed for the classic speech engine (many Windows Hindi voices are installed for newer apps only).
- **New in 0.4:** the browser extension is tested in a real Chromium on Linux, not yet in Chrome or Edge on
  Windows or macOS. MCP connections are tested against the official Python and Node servers, without sign-in
  (OAuth). Files: no text from scanned PDFs, no change to workbooks with charts, pivot tables, macros or pictures, no pictures in new documents. No run with a live model used these tools yet. On Android, the daily cap, "resume" and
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
- **New in 0.7:** whole tasks are tested on a real Windows screen with a scripted model, not yet with a live one. That includes
  buttons that change places while the model thinks or while the question is on your phone: Jester never pressed the wrong one, and
  looked or asked again when it couldn't be sure. Background work in a
  Windows program is tested with one ordinary program (WinForms); modern apps (Office, Store apps) may offer less. Use away from
  home is tested between the two programs, not over a real VPN. On macOS the tests run; nobody has used Jester on a Mac yet.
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
  the benchmark's. Real-model numbers aren't measured yet (above).
- **Zoom grounding** is unit-tested but its effect on real models hasn't been measured.
- **Not supported:** iOS (no API for this), CAPTCHAs, and anything that needs your password, PIN, OTP or
  card details (handed to you by design).
- **Models change:** prices and model names in the catalogue drift. `jester models --refresh` updates
  them, and `jester doctor` shows what works today.

## More

- [RESEARCH.md](RESEARCH.md): survey of OpenAI Skydive and the open-source agents.
- [ARCHITECTURE.md](ARCHITECTURE.md): design, safety model and phase plan.
- [docs/TOOLS.md](docs/TOOLS.md): your browser, folders, MCP connections and skills.
- [docs/BACKGROUND.md](docs/BACKGROUND.md): schedules, reminders, background tasks and workers.
- [docs/DEVICES.md](docs/DEVICES.md): your computer and your phone together.
- [docs/ANDROID.md](docs/ANDROID.md): the Android app: install, setup, safety, limits, Play Store policy.
- [docs/ADB.md](docs/ADB.md): driving a phone from your computer over ADB.
- [bench/README.md](bench/README.md): the benchmark: tasks, configs, metrics.
- [NOTICE.md](NOTICE.md): credits and licences.

Licensed under Apache-2.0.

# Using Jester on a computer: voice, shortcuts, quick commands and the on-screen pill

Type a task after **Ctrl+Alt+J**, or say "Jester, …", and Jester does it on your screen. **Esc twice** stops it at once.
This page lists everything you can say, press and see on Windows, macOS and Linux. New here? Start with the
[setup guide](SETUP.md).

![Jester answering a question about a Wikipedia page in Hinglish, in the pill at the top of the screen](images/answers-in-hinglish.png)

_Jester 0.7.0 reading a live Wikipedia page. Asked "Is page ke hisaab se Mumbai ki population kitni hai?", it answers in Hinglish.
Page text: Wikipedia, CC BY-SA._

## What you can do

| Do this | To |
|---|---|
| `jester "task"` | run one task, then exit. The terminal shows each step; the HUD shows them on screen |
| `jester app` | stay running (about 85 MB RAM idle, ready in 0.3 s). A tray icon appears where the desktop has one |
| just talk | hands-free (`jester app`; off until you turn it on in setup or the tray): the mic stays open and each sentence you say becomes a task, a correction or "stop". When the pill waits for you, just say it; otherwise start with "Jester, …". Your computer listens for "Jester" itself: until it hears that, no sound goes to your speech model, and the pill says when it can ([PRIVACY.md](PRIVACY.md) has every case). "Stop listening" turns the mic off; approvals stay click-only |
| "remember that …" | Jester keeps it on this computer (encrypted, see [Privacy](../README.md#privacy)) and uses it in later tasks: "remember that my sister is Priya", then "text my sister". "Forget …" removes it, "what do you remember?" lists it, `jester memory` too. Only your own words are kept, never text from the screen; passwords, PINs, codes and card numbers are refused. `[memory] enabled = false` turns it off |
| hear the answer | with hands-free on, replies, questions and approval prompts are read aloud with your system's own voices (free, offline). Talk over it and it stops. Hindi replies use a Hindi voice if one is installed. `[voice] speak = "always"` or `"never"` |
| connect your browser | the page itself instead of pixels: Jester clicks, types and reads in Chrome or Edge without moving your mouse. Tray → *Tools…* ([how](TOOLS.md)) |
| allow folders, add connections | Jester finds, reads and tidies files in folders you choose, and uses apps through MCP servers; each use that changes something asks first ([how](TOOLS.md)) |
| "every morning at 9 check my email", "remind me at 6 pm to call Mum" | Jester does it, or reminds you, when it's time: a ten-second countdown lets you skip a task first ([more](BACKGROUND.md)). On Android too |
| "in the background, find the cheapest flight to Goa" | works in a browser tab of its own while you keep the mouse, keyboard and screen; "in the background, in Notepad, …" works in that open Windows program (the tab needs the browser extension, [more](BACKGROUND.md#background-tasks-desktop)). On Linux also on a hidden screen, or on another Linux computer |
| "save this as a skill called weekly report" | next time just say "weekly report": the same task, guided by the steps that worked ([more](TOOLS.md#skills)). On Android too |
| "on my phone, open WhatsApp", "continue this on my phone" | your phone does it, once connected. Questions and approvals show on both, memory and files go both ways ([how](DEVICES.md)) |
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
- **Voice:** the downloads turn speech into text with the service of the key you saved. To keep audio on your computer,
  add local speech-to-text ([how](SETUP.md#install-with-python)). The first press loads the speech model (~150 MB RAM
  while loaded) and the pill shows a live transcript; Groq and OpenRouter transcribe once, on release.

## Settings

Tray icon → *Settings…*: Models, Providers, Voice, Behaviour, Appearance, Shortcuts, Privacy, Safety and Advanced, with a search over
all of them. [Every page in pictures](SETTINGS.md). In a terminal, `jester config list`, `get`, `set`, `reset`, `export` and `import` do
the same; both write `config.toml`, which never holds a key.

*Your own instructions* ("Use Firefox", "answer me in Hindi") and rules for one app go to the model with each step. They are wishes, not
permissions: the rules under **Safety → Always on** are fixed in the code, which doesn't read them.

## Quick commands that need no AI model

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

On a computer these are one key press, and need no model either:

| Say | Presses |
|---|---|
| `new tab`, `next tab`, `previous tab`, `close the tab`, `reopen the closed tab`, `reload the page`, `naya tab kholo`, `tab band karo` | the browser's own shortcut, only while a browser is in front. Anywhere else the model is asked |
| `go back` | Alt+Left. On a Mac Cmd+[, only in a browser; in other programs there the model is asked |
| `volume up`, `turn down the volume`, `awaaz kam karo` | the volume key, three times |
| `next song`, `previous song`, `skip this track`, `agla gaana chalao` | the media key. Jester says which key it pressed: it can't tell whether a player answered |

`Mute` and `pause` go to the model: they may do the opposite when it already is so. `Close the tab` closes the one in front, once, when
you have finished speaking. If you name another one ("close the YouTube tab") or several, the model finds them, and Jester counts: it closes no more tabs or
windows than your words ask for, and asks you first where they don't say how many. A tab closed by mistake comes back with
`reopen the closed tab`. The list is [spec/shortcuts.json](../spec/shortcuts.json).

New on the development branch, not in 0.12.2. These need no model either, if your request is exactly one of them:

| Say | Does |
|---|---|
| `what is 847 × 36`, `15% of 240` | the sum, exact. On the phone too |
| `open Calculator and calculate 847 × 36` | types it there, reads the display and compares it |
| `open Notepad`, `minimize Chrome`, `maximize Notepad` | that program or window |
| `go to example.com` | the page, in the browser |
| `create a file called notes.txt with the text call Sam`, `rename a.txt to b.txt` | the file, in the folders you allowed. Replacing and deleting ask you first |

**Out loud, some of these aren't even sent to your speech model.** With hands-free on and an online speech model, "Jester, …" followed by exactly
one of these is understood on your computer: `new tab`, `open a new tab`, `next tab`, `reopen the closed tab`, `volume up`, `volume down`,
`turn up the volume`, `turn down the volume`, `next song`, `previous song`, `scroll down`, `scroll up`. Only in English and in Act mode, and only
when Jester is sure; otherwise the sentence goes to your speech model as before. Orders that can lose something, such as `go back` and
`reload the page`, always wait for the full text. [What we measured](PHASE-1.md#everyday-orders-by-voice-without-sending-the-sound)

Anything longer, such as `Sam ko message bhejo` or `Mom ka message kholo`, or an app name it can't
spell, goes to the model as usual. Any model can take tasks in Hindi; this fast path only skips the model
for the trivial ones.

## The pill and the panel (HUD)

![Every state of the Jester pill in the dark theme: listening, thinking, acting, pointing, approval, paused, done, ready and error](hud/hud-states-dark.png)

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
| approval | amber, a question mark, Approve / Cancel and a ring that runs out: 10 seconds, or 20 when there is a text to read; silence means Cancel |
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
See also [the reply and ready pill](hud/hud-ready-dark.png), [a note on the screen](hud/hud-note-dark.png),
[the panel](hud/hud-acting-panel-dark.png), [over a light desktop](hud/hud-states-light.png),
[point mode](hud/hud-pointing-light.png) and [the demo video](hud/jester-hud-demo-dark.mp4).

## Related

- [Set up Jester](SETUP.md) on Windows, macOS, Linux and Android
- [Tools](TOOLS.md): your browser, folders, connections and skills
- [Schedules and background tasks](BACKGROUND.md)
- [Common questions](FAQ.md)

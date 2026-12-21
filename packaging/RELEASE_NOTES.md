Jester is an open-source assistant that sees your screen and does what you ask, with the AI model you choose.

## What's new in 0.2.0

- **Hands-free.** Start Jester and just talk: no key to hold, nothing to click between tasks. A short
  pause ends your sentence and Jester starts. After a task, say the next one; later, or while it works,
  start with "Jester, …". "Stop" always works, "thanks" puts the pill away, "stop listening" turns the
  microphone off (back on from the tray). Silence is never sent: only your sentences are transcribed, a
  few cents for an hour of talking. Approvals still need a click, so a video or a call can't approve
  anything. On Android, turn on **Hands-free voice** on the home screen: the same rules, while you use any
  app. It listens with the phone's own speech recognition, like Google's Voice Access (free, no key), or with
  your cloud key if you prefer.
- **Interrupt it by talking.** When you start speaking while Jester works, it holds its next click or tap
  until it knows what you said. "Stop", "wait", "no no" or "ruko" anywhere in a short sentence stops it.
  On Android the notification has **Stop task** too.
- **No more invented commands.** Background noise (a fan, a TV, typing) is no longer turned into a made-up
  task: steady noise never leaves the device, the speech model must answer "nothing" when nobody spoke, and
  transcripts that look invented are ignored.
- **Voice is more reliable.** Quiet laptop microphones are no longer cut off as silence ("I didn't catch
  that"), and a second speech model is asked before Jester gives up.
- **Jester stays with you.** After a task the pill no longer closes: the answer appears on the screen and
  the pill waits for the next task. Click it to type, or hold Ctrl+Alt+V and speak. "hi" gets a reply.
- **Give it more while it works.** New tasks wait their turn in a queue and start by themselves.
  Corrections steer the current task, and "stop", "don't do that" or "no, open Spotify instead" stop or
  replace it. Jester decides which: clear words on your computer, anything else in one short call.
- **It writes on your screen.** Answers are wrapped under the pill instead of cut off at 40 characters.
  While it works, Jester can circle, point at, box or underline something and leave a note beside it.
- **Voice runs straight away**, also from the command bar's mic, no Enter needed. It's faster too: the
  connection opens while you talk, silence is trimmed, and a quicker, cheaper speech model goes first.
- **Instant steps.** A new default profile, **instant**: most steps are "click the next thing", and a
  small decision model (Liquid d1.3, through OpenRouter's Decisions API) answers that in one short call
  instead of a full chat turn. When it isn't sure (below 60% confidence), thinks the task is done or that
  the last step failed, or picks something risky, the chat model takes over. Safety rules still decide
  what needs your approval; a decision model can never approve anything. On the desktop and on Android.
  `--profile fast-cheap` (on Android, *Settings → Profile*) keeps the old behaviour.
- **No more long thinking.** DeepSeek V4.1 Flash and Qwen4 were "thinking" at length before every answer.
  Thinking is now switched off; a model that can't switch it off is capped at low effort. For a hard
  task, `jester run --think low "..."` lets the planner think briefly for that one task.
- **Share the mouse.** Keep using your computer while Jester thinks. Before it clicks or types it waits
  until you let go, then puts your pointer back.
- **Voice works in the downloads** with the key you pasted (OpenRouter, Gemini or Groq).
- **Setup is cheaper and quicker to reopen:** model speeds are measured once a day.
- **Android:** if Play Protect blocks the install, install over USB with `adb install`. Replies are shown
  in full on the pill.
- **Setup guide** for every system: [docs/SETUP.md](https://github.com/Projectmonetspace/Jester/blob/v0.2.0/docs/SETUP.md).

## Downloads

| File | For |
|---|---|
| `jester-<version>.apk` | Android 11 or later. Open it on the phone; if Play Protect blocks it, run `adb install jester-<version>.apk` from a computer |
| `jester-<version>-windows-x64.zip` | Windows 10/11. Unzip, then open `Jester\Jester.exe` |
| `jester-<version>-macos-arm64.zip` | Macs with Apple silicon (macOS 12 or later). Unzip, move `Jester.app` to Applications |
| `jester-<version>-linux-x64.tar.gz` | Linux with X11 (Ubuntu 22.04 or later). Unpack, then run `Jester/Jester` |
| `jester-*.whl`, `jester_core-*.whl` | Python 3.11+: `pip install jester_core-*.whl jester-*.whl`, then `jester setup` |

## First run

Open Jester and paste an **OpenRouter** key (`sk-or-…`, from openrouter.ai/keys) or a **Gemini** key
(`AIza…`, free tier, from aistudio.google.com/apikey). Jester checks the key, loads the models and picks
one for you. It shows the recommended, fastest (timed on your key), cheapest, smartest and free models;
choose another any time. On the desktop: tray icon → *Models and keys…*. On Android: Settings → *Model*.
Without OpenRouter credits, Jester picks a free model (daily request limit).

Desktop: **Ctrl+Alt+J** opens the command bar, **Esc Esc** stops. In a terminal, `jester-cli` (in the
same folder, or inside `Jester.app/Contents/MacOS/`) is the `jester` command.

## These builds are not signed yet

- **Windows:** SmartScreen may warn. Choose *More info* → *Run anyway*.
- **macOS:** the first open is blocked. Open System Settings → Privacy & Security → *Open Anyway*, or run
  `xattr -dr com.apple.quarantine /Applications/Jester.app`. Then allow Jester under *Accessibility*,
  *Screen Recording* and *Input Monitoring*.
- **Linux:** if Qt reports a missing `xcb` plugin, install `libxcb-cursor0`; for voice, `libportaudio2`. Wayland sessions are limited;
  use an X11 session.
- **Android:** until a release key is set up, each build is signed with a new throwaway debug key, so
  Android won't install it over an earlier Jester. Uninstall the old app first; that also deletes its
  saved key. Not on Google Play by design (it restricts Accessibility apps).

Voice in the downloads sends your speech to the service of the key you saved (OpenRouter, Gemini or Groq)
to turn it into text. To keep audio on your computer, install from Python with local speech-to-text
(`pip install 'jester[voice]'`). Windows was tried by hand on 0.1.0; macOS and real Android phones have not
been tested by hand yet. Please report what you find.

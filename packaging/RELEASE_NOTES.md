Jester is an open-source assistant that sees your screen and does what you ask, with the AI model you choose.

## What's new in 0.1.1

- **Much faster steps.** Models such as DeepSeek V4.1 Flash and Qwen4 were "thinking" at length before every
  answer; Jester now asks them not to (`[planner] reasoning_effort` changes it).
- **Share the mouse.** You can keep using your computer while Jester thinks. Before it clicks or types it
  waits until you let go, then puts your pointer back where you left it. Input during an action still
  pauses it.
- **Voice works in the downloads** with the key you pasted (OpenRouter, Gemini or Groq). No install needed.
- **Android:** if Play Protect blocks the install ("App blocked to protect your device"), install over USB
  with `adb install`; step-by-step in the setup guide.
- **Setup guide** for every system: [docs/SETUP.md](https://github.com/Projectmonetspace/Jester/blob/v0.1.1/docs/SETUP.md).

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

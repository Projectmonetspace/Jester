Jester is an open-source assistant that sees your screen and does what you ask, with the AI model you choose.

## Downloads

| File | For |
|---|---|
| `jester-<version>.apk` | Android 11 or later. Open it on the phone, or run `adb install jester-<version>.apk` |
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
- **Linux:** if Qt reports a missing `xcb` plugin, install `libxcb-cursor0`. Wayland sessions are limited;
  use an X11 session.
- **Android:** until a release key is set up, each build is signed with a new throwaway debug key, so
  Android won't install it over an earlier Jester. Uninstall the old app first; that also deletes its
  saved key. Not on Google Play by design (it restricts Accessibility apps).

Voice on the desktop needs the Python install (`pip install 'jester[voice]'`); the downloads leave it out
to stay small. Windows, macOS and real Android phones have not been tested by hand yet; please report
what you find.

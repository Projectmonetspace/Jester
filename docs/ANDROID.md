# Jester for Android: install, setup and limits

Jester for Android is a free app that uses your phone for you: you type or say a task, and it taps, types and swipes until it is done.
It needs Android 11 or later and no computer or root. It is written in Kotlin and
reads the screen through Android's Accessibility API. It
uses the same brain as the desktop app (the same prompts, safety rules and action schema from `/spec`), ported
to Kotlin and checked against the same test fixtures.

The APK is about **3.7 MB**. It is distributed through **GitHub Releases only**, not Google Play (see
[why](#why-not-google-play)).

To drive a phone from your computer instead, with nothing installed on it, see [ADB mode](ADB.md).

## Install

**On the phone:**
1. Open the repository's **Releases** page in the phone's browser and download `jester-<version>.apk`.
2. Open it. Android asks you to allow installs from your browser (or Files app) once: allow it, then install.
3. Play Protect may warn that the app is unknown. That's expected for apps outside Google Play. Check the
   SHA-256 against `SHA256SUMS.txt` on the release if you want to be sure it's ours.

**"App blocked to protect your device":** in India, Singapore and some other countries Play Protect's
*enhanced fraud protection* blocks any app that declares an Accessibility service when it is installed from
a browser, a messaging app or a file manager. Install it over USB with `adb install` instead (below; step
by step in [SETUP.md](SETUP.md#6-android-phone)), or turn off *Play Store → Play Protect → ⚙ → Scan apps
with Play Protect* while you install and back on afterwards.

**From a computer (ADB):**
```bash
adb install jester-0.14.2.apk             # first install
adb install -r jester-0.14.2.apk          # update, keeping settings and keys (needs a release key)
```

**Build it yourself:**
```bash
cd android
./gradlew :agent:test                    # pure Kotlin, any JDK 17+, no Android SDK needed
./gradlew :app:assembleRelease           # needs the Android SDK (ANDROID_HOME or local.properties)
# → app/build/outputs/apk/release/app-release.apk
```
Without signing secrets, release builds are signed with a debug key so they install. On CI that key is
new for every run, so no build installs over another until the secrets are set.
`uv run --with cryptography packaging/android_key.py` makes a key and writes down the four secrets to add on GitHub. To
sign with your own key on your computer, set `JESTER_KEYSTORE`, `JESTER_KEYSTORE_PASSWORD`, `JESTER_KEY_ALIAS` and `JESTER_KEY_PASSWORD`. In CI,
add the four `ANDROID_*` secrets that `.github/workflows/android.yml` lists. Keep the same key forever:
Android refuses an update signed with a different key, so users would have to uninstall first (which
deletes their saved keys).

## Set up (the app walks you through it)

1. **Turn on Accessibility:** Settings → Accessibility → *Installed apps* (or *Downloaded apps*) →
   **Jester** → On.
   - **"Restricted setting"** (Android 13+): Android greys out Accessibility for sideloaded apps until you
     allow it. Open *App info* for Jester, tap **⋮** (top right) → **Allow restricted settings**, then turn
     Jester on again. Some phones (Samsung, Xiaomi) word or place this differently.
   - Battery savers on some phones (Xiaomi, Huawei, Oppo) kill accessibility services. If Jester keeps
     turning off, set its battery use to *Unrestricted*.
2. **Allow notifications:** the running-task notification carries the Stop button.
3. **Paste a model key.** Paste an OpenRouter key (`sk-or-…`) or a Gemini key (`AIza…`). Jester can tell which
   is which.
   - **An OpenRouter key** is checked with OpenRouter first and saved only if it's accepted. Jester then
     loads OpenRouter's live model list and shows these suggestions, each with an estimated cost per
     20-step task:
     - **Recommended:** the default model.
     - **Fastest:** each suggestion gets one tiny request on your key; under a cent in total.
     - **Cheapest.**
     - **Smartest.**
     - **Free.**

     Jester uses the recommended model, or the free one if the account has no credits. Tap another to switch,
     now or later in Settings → *Models*. There, each job (clicker, planner, pixel finder, voice) opens the full list, with search,
     filters and a speed test ([more](SETUP.md)).
   - **A Gemini key** (free tier) sets Gemini Flash for planning and for finding things on the screen.
   - **Local, $0:** run Ollama or LM Studio on your computer, enter its address in Settings → *Local model
     server* (e.g. `http://192.168.1.20:11434/v1`), and choose *local-free*.

   Keys are encrypted with a key held in the Android Keystore (`EncryptedSharedPreferences`), excluded from
   cloud backup and device transfer, and redacted from every log line.
4. Optional: make Jester the **digital assistant** (Settings → Apps → Default apps → Digital assistant app).
   The assistant gesture (long-press home, or swipe from a bottom corner) then opens Jester's quick sheet
   over any app.

**Try the demo first:** *Try the demo* on the home screen runs a task on a pretend phone inside the app.
Nothing real is touched. Without a key it replays a scripted model, so you can see the approval step.

## Using it

| Do this | To |
|---|---|
| Type a task in the app, or in the quick sheet, and tap **Go** | Jester steps aside and works on the app you were in |
| **Do it / Show me** | *Show me* never taps: it puts a marker on the screen with an instruction, and you tap **Done** |
| **Hands-free voice** (off until you choose it in setup or on the home screen) | just talk, no taps: the microphone stays open (a foreground service with a *Jester is listening* notification) and each sentence becomes a task, a correction or "stop". After a task the pill takes your next sentence for 30 s; otherwise start with "Jester, …". Talking while it works holds its next tap, and "stop" or "ruko" anywhere in a short sentence stops it (or **Stop task** in the notification). "Thanks" hides the pill, "stop listening" turns the mic off. Who turns speech into text: see *Voice* under the limits below |
| 🎙 | talk instead of typing. *System* uses the phone's recogniser (on-device when the phone offers it); *Groq* uses Whisper (needs `GROQ_API_KEY`) |
| Open the quick sheet while a task runs | tell it something new ("use my work account"); Jester stops waiting for the model and asks it again with your words. "Then open YouTube" goes on the list for after this task. "Go back" and "scroll down" are done at once, "go to the home screen" ends the task and goes there |
| "save this as a skill called morning music" (after a task) | next time just say "morning music": the same task, guided by the steps that worked. *Settings → Skills* lists and deletes them ([more](TOOLS.md#skills)) |
| "every day at 9 check my email", "remind me at 6 pm to call Mum" | done, or shown as a reminder, when it's time. Unlocked phone: a ten-second countdown with **Skip** and **Start now**. Locked: a notification starts it when you tap. *Settings → Schedules* lists them ([more](BACKGROUND.md)) |
| "on my computer, …", "continue this on my computer" | your computer does it, once the two are connected (home screen → **Your computer**, [more](DEVICES.md)) |
| **Touch the screen** | Jester pauses at once. **Resume** on the overlay continues |
| **Stop** on the overlay, **Stop** in the notification, or **volume-down twice** within a second | stop at once |

The overlay pill shows what Jester is doing and its last steps. Before it sends, calls, deletes, buys,
submits or changes a setting, the pill asks **Approve / Cancel**. Only a tap on the pill can approve, and
it cancels by itself after 15 seconds. Password, PIN, one-time-code and card steps are **never typed**: the
pill says *"This step needs your password, code or payment details. Please do it yourself, then press
Resume."*

Every step is logged on the phone (`files/logs/<task>/steps.jsonl`, with keys redacted, encrypted like memory, tasks, schedules
and skills with a key from the Android Keystore).
Settings → *Step log* turns this off or deletes the logs.

**Quick commands.** Obvious one-step commands run on the phone without calling a model, so they're instant,
free and work offline. The English ones are `open YouTube`, `go back`, `go home`, `scroll down` and
`recent apps`. Hindi and Hinglish work too, in Latin or Devanagari letters:

| Say | Does |
|---|---|
| `YouTube kholo`, `WhatsApp khol do`, `zara camera kholo na`, `यूट्यूब खोलो`, `कैमरा चालू करो` | open that app |
| `peeche jao`, `वापस जाओ` | back |
| `home pe jao`, `होम पर जाओ` | home |
| `neeche scroll karo`, `ऊपर स्क्रॉल करो` | scroll |

Common apps are known by their Devanagari names: YouTube, WhatsApp, Camera, Settings, Clock, Calculator,
Chrome, Gmail, Maps, Phone, Messages, Gallery, Contacts, Instagram, Spotify, Play Store, Photos and
Calendar. Longer requests (`Sam ko message bhejo`), or an app name Jester can't spell in Latin letters,
go to the model as usual.

### Local minimize and task logs

In Act mode, say “minimize Chrome” with Chrome in front, or “minimize this app”. Jester uses Android's Home
action once. It checks the foreground app again before acting and never launches an app for this shortcut.
For a list it can only background the matching foreground app. Speech transcription may still use your provider.
Open **Task logs** on the home screen to inspect recent saved steps and model use. This only reads existing logs.

### Parallel tasks and Swarm

Use Jester 0.9.0 or later on both devices. Say “Jester, swarm” for a walkthrough.
See [voice commands and recordings](BACKGROUND.md#parallel-tasks).

Open **Your computer → Parallel tasks** and pair a computer running the updated desktop app. On the computer,
enable Act mode and Stay ready after a task, and connect the Jester extension in Chrome or Edge.
Switch the phone to Act mode too. For two tabs, enable **Allow Swarm on request** under **Tools → Parallel tasks** on the computer.
Start one browser task or enter two independent tasks and tap **Run both tasks**. You can stop either separately.
The phone remains available for one foreground task. Each browser task runs on the paired computer and uses its
model settings. The two tabs share browser sign-ins. Swarm stays off when the computer fails the
[hardware check](BACKGROUND.md#parallel-tasks). Tap **Check computer again** after freeing memory.
The phone does not run a second accessibility controller or a background browser.

With [Jester 0.9.0](ORCHESTRATOR.md) on both devices, turn on **Allow automatic Orchestrator research**
on the computer, then tap **Check computer again**. Enter a single web research goal and tap **Start research**,
or say “Jester, compare admission prices at the Louvre and the Prado.” The computer runs the workers and sends back one answer.
Say “stop task three” to stop that worker or “stop orchestrator” to stop the whole group.

## How it works

| Piece | Code |
|---|---|
| Agent loop, parsing, safety gate, prompts, providers, fallback router | `android/agent` (pure Kotlin, same contract as `core/`; it passes the shared `/spec/fixtures` cases) |
| Screen reading: the tree of every app and system window, ids in reading order | `A11yTree.kt` |
| Screenshots: `takeScreenshot()`, downscaled to a 1280-px long edge; the HUD is painted over before the model sees it | `JesterService.kt`, `BitmapImage.kt` |
| Acting: `dispatchGesture` (tap, long-press, swipe, drag), `ACTION_SET_TEXT` + `ACTION_IME_ENTER`, global Back/Home/Recents, launching apps by name | `JesterService.kt` |
| Overlay: Compose in `TYPE_ACCESSIBILITY_OVERLAY` windows (no "draw over apps" permission). The pill is flat and near-black, with the same orb as the desktop (`Orb.kt`). A separate untouchable layer draws tap ripples and *Show me* markers | `Overlay.kt`, `HudUi.kt` |
| Takeover: a 1-pixel overlay with `FLAG_WATCH_OUTSIDE_TOUCH` sees every touch; touches during Jester's own gestures are ignored | `Overlay.kt` |
| Stops: overlay button, notification action, volume-down twice (`onKeyEvent`) | `HudUi.kt`, `TaskRunner.kt`, `JesterService.kt` |
| Schedules: one exact alarm for the next one due, set again after a restart, an update or a time change | `Schedules.kt` (shared phrases), `Scheduled.kt` |
| The link to your computer | `Peer.kt` (link, pairing), `Together.kt` (tasks, answers, memory, files), `ComputerScreen.kt` |
| Keys | `Keys.kt` (EncryptedSharedPreferences, AES-256-GCM, Keystore master key) |

The phone's own screen-reader data usually has the target, so most steps send only the element list and no
screenshot, like the desktop app. A screenshot goes to the model only when the tree is sparse, after a failed
step or a takeover, or when the model asks to look.

## Limits

- **Apps that hide from Accessibility:** banking apps and some games mark windows secure or expose no tree.
  Screenshots of secure windows come back black, and Jester can't help there. Games and custom-drawn UIs
  (Flutter without semantics, Unity) need the vision grounder, which is slower.
- **Typing** uses `ACTION_SET_TEXT`, which replaces the field's text. Fields that only react to key presses
  (some PIN pads, terminal emulators) won't see it. Jester never types into PIN or password fields anyway.
- **One display:** Jester sees and acts on the main display only.
- **Hands-free:** Android only lets an app open the microphone from the foreground, so listening starts
  when you open Jester (and again after a restart). Calls take the microphone away while they last.
  Approvals are tap-only: a voice from a video or a call can't approve anything.
- **Voice:** the system recogniser may send audio over the internet (to Google on most phones) unless the phone offers
  on-device recognition for your language (Android 12+ on many phones). With hands-free on, that includes what is said before
  the wake word. Setup, the home screen, the notification and the pill say when it can happen. *Settings → Hands-free* has two
  other ways. **Jester's own detector** hears "Jester" and "stop" on the phone and sends nothing before that; it is a download
  of 55 MB, not part of the app, and what follows "Jester" goes to your OpenRouter, Gemini or Groq key. **Your key for every
  sentence** also sends what isn't for Jester, so it asks for a clear yes first, and again when the provider changes. A phone
  without a recogniser never uses it by itself: hands-free stays off and says why. See [PRIVACY.md](PRIVACY.md).
- **Tested:** the Kotlin core runs on the JVM in CI. The release APK has been run on an
  Android 11 emulator: onboarding, the Keystore (keys stored encrypted), the demo with approve and
  time-out, a real `open_app` through the service, touch takeover, volume-down twice and the notification's
  Stop. It is in use on Vivo and Xiaomi phones. New in 0.4 and tested only on simulated screens: skills, the daily
  cap, "resume" after a crash and the check of "done". New in 0.5: the tests open the real app on a simulated phone
  (Robolectric), including alarms, reminders, the countdown and the tap to start; not yet tried on a real phone. New in
  0.6: the same app connected to the real desktop code; not yet a real phone over Wi-Fi.
- **Without internet:** a model on the phone can answer questions and take simple steps, after a download of 0.5 or 2.5 GB.
  [What it can and can't do](PHASE-7.md#a-model-on-the-phone-itself). Not yet tried on a real phone.
- **Schedules:** a phone that closes idle apps (Xiaomi, vivo, Oppo) needs *Autostart* allowed. *Force stop* clears all
  alarms until you open Jester again.

## Testing on an emulator

```bash
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb shell settings put secure enabled_accessibility_services dev.jester.app/.JesterService
adb shell settings put secure accessibility_enabled 1
```
- `uiautomator dump` (and anything else built on UiAutomation) pauses all accessibility services while it
  runs, so Jester reads as off. Drive the emulator with screenshots and `input tap` instead.
- `adb shell input keyevent` doesn't pass through the accessibility key filter, so it can't test
  volume-down twice. A hardware key event can: as root, write two KEY_VOLUMEDOWN presses to the input
  device that has the volume keys (`getevent -pl` lists it).
- Touches are ignored on purpose while an approval, hand-off or question is waiting, and during Jester's
  own gestures. Test takeover while Jester is thinking or acting.

## Why not Google Play

Google Play's policy on the Accessibility API allows it only for apps whose core purpose is helping people
with disabilities, or for narrowly declared use cases. Every such app must pass a review and show a prominent
disclosure. A general-purpose agent that reads the screen and acts across all apps falls outside what Play
permits, and declaring `isAccessibilityTool` would be untrue for Jester. Play also restricts apps that
automate other apps' UIs or that send screen content to remote AI services without that review.

There is one more reason. Jester's own wake word detector is a download of 55 MB, and part of it is a program library
(`libvosk.so`). Google Play doesn't let an app download program code from anywhere but Play. That is allowed for the APK from
GitHub, where it keeps the app small. **A version for Google Play would have to include the library in the app** (the speech
model is data and may still be downloaded). There is no such version now.

So Jester targets **sideloading** through GitHub Releases instead:
- The source is public, and so is the workflow that builds each APK; each release lists SHA-256 checksums. From 0.6 on
  GitHub also signs a proof of which commit and workflow built it: `gh attestation verify jester-<version>.apk --repo
  Projectmonetspace/Jester`.
- Android will apply stricter rules to sideloaded apps over time, such as developer verification, being
  rolled out from 2026. The plan is to register a free verified developer identity for the release key, so
  the APK keeps installing normally on certified phones. ADB install (`adb install`) stays available for
  developers either way.
- F-Droid is a possible later channel. It builds from source, so it would need reproducible builds.

## Related

- [Set up Jester on every system](SETUP.md)
- [Connect the phone and your computer](DEVICES.md)
- [Schedules and reminders](BACKGROUND.md)
- [Use a local model from the phone](MODELS.md#on-the-phone)
- [Common questions](FAQ.md)

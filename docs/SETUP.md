# Install and set up Jester on Windows, macOS, Linux and Android

Download Jester, paste a model key, and ask for your first task. This guide shows each step for every system. Jester isn't signed with
a paid certificate, so each system warns you once; the steps below say what to click.

**Contents:** [1. Get a key](#1-get-a-model-key) · [2. Windows](#2-windows) · [3. macOS](#3-macos) ·
[4. Linux](#4-linux) · [5. Using Jester on a computer](#5-using-jester-on-a-computer) ·
[6. Android phone](#6-android-phone) · [7. A phone from your computer](#7-a-phone-from-your-computer) ·
[8. Picking a model](#8-picking-a-model) · [9. Troubleshooting](#9-troubleshooting) ·
[Install with Python](#install-with-python) · [Check a download](#check-a-download)

Downloads are on the [Releases page](https://github.com/Projectmonetspace/Jester/releases/latest).

---

## 1. Get a model key

Jester works with any AI model; the easiest start is one **OpenRouter** key, which reaches hundreds of models.

On a computer, *Settings → Providers → OpenRouter → Sign in* does the first two steps in your browser. By hand:

1. Sign in at [openrouter.ai](https://openrouter.ai) and open [openrouter.ai/keys](https://openrouter.ai/keys).
2. Create a key and copy it (it starts with `sk-or-`).
3. Add a few dollars of credit under *Credits*. A typical 20-step task costs well under one US cent with the
   recommended model. Without credits Jester still works, using a free model, but free models are slower
   and limited to a number of requests per day.

**A ChatGPT plan** works too, on a computer: *Continue with ChatGPT* on the same page. [What that means](MODELS.md#your-chatgpt-plan).

**Free alternative:** a Gemini key from [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
(starts with `AIza`) uses Google's free tier.

Jester keeps keys in the system keychain (Windows Credential Manager, macOS Keychain, the Secret Service on
Linux, the Android Keystore on the phone) and never writes them to logs.

---

## 2. Windows

1. Download `jester-<version>-windows-x64-setup.exe` and open it.
2. SmartScreen says *Windows protected your PC*. Click **More info** → **Run anyway**. It asks once per version.
3. Click through the installer. It installs for your user only and needs no administrator password. Jester is then in
   the Start menu.
4. The **Set up Jester** window opens. Paste your key and click **Save key**; Jester checks the key, loads
   the models and picks one (see [Picking a model](#8-picking-a-model)). Click **Done**.
5. Jester now sits in the system tray (the three-dot icon, maybe under the **^** arrow). Click it to type a
   task; right-click it for *New task…*, *Stop*, *Settings…* and *Quit Jester*.

**Start with Windows (optional):** tray icon → **Tools… → Schedule → Start Jester when I sign in**.

**Apps running as administrator** (some installers, Task Manager, admin terminals) ignore clicks from
normal apps; that's a Windows rule. Run Jester as administrator only if you need to control those.

**Update** (from the version after 0.11.1): tray icon → **Check for updates…** opens *Settings → About*. **Get** downloads the new version,
checks that it was built from Jester's source, and tries it. **Restart** puts it in place; if it doesn't start, the old one comes back.
**Go back** returns to the version before. *Settings → Behaviour → Get updates ready* does the download by itself, never the restart.
From 0.11.1 or older, download the
new setup file and run it; it closes Jester and replaces it. Your key, settings and history stay (they live in
`%APPDATA%\jester` and Credential Manager). **Remove:** *Settings → Apps → Jester → Uninstall*.

**Without installing:** `jester-<version>-windows-x64.zip` is the same program in a folder. Extract it somewhere that
stays put and run **Jester.exe**; to update, quit Jester and extract the new zip over it. If you used the zip until now,
quit that Jester before you install, then delete its folder.

---

## 3. macOS

Nobody has tried Jester on a real Mac yet. Please tell us what you find.

Builds are for Apple silicon (M1 and later).

1. Download `jester-<version>-macos-arm64.dmg` (if a release has none, its Mac build didn't run: use [Install with Python](#install-with-python)), open it, and drag **Jester** onto *Applications*.
2. Open it. macOS says it can't check it for malware. Open **System Settings → Privacy & Security**, scroll
   down and click **Open Anyway**. (Or, in Terminal: `xattr -dr com.apple.quarantine /Applications/Jester.app`.)
3. Paste your key in the setup window, as in step 4 for Windows.
4. Give Jester the permissions it asks for under **System Settings → Privacy & Security**:
   - **Screen Recording** (to see the screen)
   - **Accessibility** (to click and type, and to read buttons and fields)
   - **Input Monitoring** (for the hotkeys and so it pauses when you take over)
   - **Microphone** (only if you use voice)

   After changing these, quit Jester and open it again.

**Update:** the menu bar icon → **Check for updates…**, as on Windows. macOS may ask for the permissions again,
because the app isn't signed: remove Jester from the lists and add it anew. macOS may also ask whether *Jester* (or *jester-cli*) may
use a key named "jester" in your keychain: that is your own API key and the key your memory is encrypted with. Choose **Always Allow**.

---

## 4. Linux

Tested on X11. Wayland blocks screen capture, input and global hotkeys for normal apps, so log in to an X11
(or XWayland) session.

**Debian, Ubuntu, Mint** (Ubuntu 22.04 or later):

```bash
sudo apt install ./jester_<version>_amd64.deb   # then Jester is in the menu, and `jester` in the terminal
```

The same command with a newer file updates it, `sudo apt remove jester` removes it. Your settings stay.

**Other distributions:**

```bash
tar xzf jester-<version>-linux-x64.tar.gz
sudo apt install libxcb-cursor0 libportaudio2   # Qt's window plugin; the microphone (voice)
./Jester/Jester
```

Accessibility uses AT-SPI, which GNOME, KDE and Xfce turn on by default. Electron and Chromium apps share
their buttons and fields only when started with `--force-renderer-accessibility`.

---

## 5. Using Jester on a computer

| Do this | And Jester |
|---|---|
| **just talk** (hands-free, off until you turn it on) | the microphone stays open while Jester runs. Start with "Jester, …"; when the pill is waiting for your next task, just say it. No key, no click |
| **Ctrl+Alt+J** | opens the command bar. Type a task, **Enter** runs it. **Tab** switches between *Do it* and *Show me* (it points instead of acting) |
| hold **Ctrl+Alt+V**, speak, let go | runs what you said, straight away (also from the command bar's mic) |
| type or say something **while it works** | Jester decides what you meant: a correction for the current task ("use the cheaper one"), a new task for after ("then email it to Sam": it waits its turn), or a stop ("stop", "don't do that", "no, open Spotify instead") |
| **Esc Esc** (twice within a second) or **Ctrl+Alt+X** | stops at once and drops anything queued |
| **Hide** on the pill | puts the pill and Jester's notes away until the next task |
| **Ctrl+Alt+H** | shows or hides the step panel |

**Hands-free, like a conversation.** It is off on a new install. Turn it on in setup, on the *Voice* page, or with
**Hands-free listening** in the tray menu. (If you had Jester before hands-free became a choice, it stays as you had it.)
Say "Jester, …", a task, and pause: about 0.7 s of quiet ends your sentence and Jester starts. No key to hold, no Enter, no click. After a
task the pill says *Listening for your next task*, so just say the next one. After 30 s of quiet it
switches to *Say "Jester, …"*, so a song or video it started can't be taken for a task. From then on,
and while it works, start with the wake word: "Jester, open my email", "Hey Jester, play some music",
or "open YouTube, Jester" (say the name first if you use an online speech model). "Jester" on its own makes it listen ("Yes? I'm listening"). For a few seconds
after you speak to it, follow-ups need no wake word ("and search for flights to Goa").

**Apps open while you still speak.** Say "Jester, open Chrome and search for flights to Goa": Chrome opens at about the "and", and the
search follows when you have finished. "Jester, open Chrome" opens it as soon as you stop. Only opening or switching to one app, called by its whole name, may start early. Typing, clicking and
sending never do, and the blocked apps stay blocked. It waits when you start with "don't", "if" or "how do I". If you change your mind after
the "and", the app stays open and Jester says so. On a computer this needs one more download (41 MB, and about 46 MB more
memory): *Voice* page, **Get the files**. Then it works hands-free and with the talk key. It understands English commands there, and when it isn't sure of the app's name it waits for the
whole sentence: in our tests with computer voices it opened early in about 2 of 3 sentences, and never the wrong app in 940 trick
sentences. On the phone it works with the phone's own speech recognition, also for "Chrome kholo aur …". To turn it off:
**Open apps while you are still speaking**, or `early = false` under `[voice]`.

"Open Chrome and search for …" needs no model at all. On Windows the words go straight to Chrome, Edge, Brave, Vivaldi or Firefox, which
search with the engine you set there. On Android, Chrome (always with Google), YouTube and Play Store take them directly too. Elsewhere Jester
types them into the address bar, or into the app's own search field if that shows up within a few seconds.

A model that says nothing for 8 seconds is left for the next one on your list (24 seconds for the last one). Where answers usually take
longer to begin, as on a slow connection, Jester waits longer.

It doesn't sit through those seconds: when a model hasn't begun to answer after 2.5 seconds, Jester also asks the next one on your list, and
uses whichever answers first. The one that isn't used may still cost you its share, so a slow step can cost up to twice as much. To
switch this off: *Settings → Advanced → Ask a second model when the first is slow* (`[planner] second_model = false`). With only one model, or
one saved key, in the list there is nobody else to ask.

**Interrupting.** The moment you start talking while Jester works, it holds its next click until it knows
what you said. "Stop", "wait", "no no", "ruko" or "band karo" anywhere in a short sentence ("Jester, that's
wrong, stop") stops it, wake word or not. "Then …" or "after that …" puts a task on the list for after this one. **Esc Esc** always works too. "Thanks" or "that's all" puts the pill away. "Stop listening" turns the microphone off;
turn it back on from the tray icon (**Hands-free listening**) or hold **Ctrl+Alt+V** to talk.

**Talking while Jester speaks.** Say its name and it falls silent and listens; its own words are taken out of what it heard. This works
best when its voice in your microphone is quieter than yours. With loudspeakers turned up it can miss the name: use headphones,
turn the voice down, or press the talk key. With Whisper on your own computer and no detector, it finishes its sentence first.
While a task runs and the follow-up time is over, start with "Jester", as before, so that other talk stays on your computer.

**Who hears you.** Turning speech into text is usually done by an online model, with your OpenRouter, Gemini or Groq key. Jester
listens for its name on your computer, without that model: until it hears "Jester", no sound leaves the computer. Then that one
sentence is sent, without what was said before the name. After that, follow-ups are sent without the name while the conversation
goes on: for `follow_s` (20 s) after you speak to it, while it asks you something, and while the pill waits for your next task (30
s). Whenever sound can go out, the pill and the tray menu say *What you say goes to OpenRouter* (or whoever it is). A task you
type, or one from a schedule, doesn't open that window. "Stop" is also heard on your computer, without the name and without
sending anything. If another sentence sounds like "Jester", it is sent once, found not to be for Jester, and ignored; in our tests
that was about 1 in 300 ordinary sentences, or twice in an hour of people talking. **To stop Jester, say "ruko" or "stop", or
press Esc twice.** "bas" works too, but about one in five is missed, and more without the Hindi files. Setup asks **Do you also
speak Hindi?** (also on the *Voice* page): with *Yes* (a download of 44 MB, once, and about 100 MB more memory) Hindi stop words
are heard better, "ruko" inside a sentence 9 times in 10 instead of 3 in 4. **Test my voice** on the same page shows how many of
your own "Jester" and stop words it hears; nothing is sent or saved. What happens to sound in each case is in
[PRIVACY.md](PRIVACY.md). Another `wake_word` must be an English word or name. The desktop downloads include what this needs. With
Python, add `--extra handsfree` ([how](#install-with-python)), and setup fetches the wake word files (41 MB) once. With
speech-to-text on your own computer ([how](#install-with-python)), nothing is sent at all.

A steady fan or hum is recognised and left out. Anything that reads like a made-up transcript (subtitle boilerplate, the same
words over and over, more words than fit the audio) is ignored (about $0.00001 a second of speech with OpenRouter, so even an hour
of talking costs a few cents). Approvals stay click-only on purpose: a voice from a video or a call must never approve a payment
or a send. In `[voice]` you can set `wake_word`, `pause_s` (how long a pause ends a sentence), `follow_s`, `ready_listen_s` and
`hands_free`. `wake_word = ""` (every sentence counts) works only with speech-to-text on your own computer.

**It stays with you.** After a task the pill doesn't close: Jester's answer appears on the screen under
it, then the pill waits for the next task. Speak, click it to type, or hold **Ctrl+Alt+V** to talk.
"hi" gets a reply instead of a closed pill. Jester can also write notes on the screen while it works and
circle or point at what it's talking about. A small gold number on the orb counts the tasks waiting.
To close the pill after every task instead, set `stay_open = false` under `[desktop]`; to check what you
said before it runs, set `auto_send = false` under `[voice]`.

**It talks back.** With hands-free on, Jester reads its answers, its questions and what it wants you to
approve aloud, with the voices your system already has (Windows' built-in speech, `say` on a Mac,
espeak-ng on Linux). Nothing is downloaded or sent anywhere for this. Start talking and it stops at once;
it knows its own voice, so the speakers don't count as you. Hindi answers (in Devanagari) use a Hindi voice
if one is installed for Windows' classic speech engine, otherwise they're only shown. In `[voice]`:
`speak = "always"` (also without hands-free) or `"never"`, `speak_rate` from -10 to 10, `speak_voice` for a
voice by name.

**It remembers what you tell it.** "Remember that my sister is Priya", "keep in mind I'm vegetarian",
"yaad rakho ki mera office Andheri mein hai": Jester keeps it on this computer and uses it in later tasks
("text my sister I'm late"). "What do you remember?" lists it, "forget my sister" removes it, and
`jester-cli memory` lists, adds, forgets or clears everything. Only your own words are kept, never text
from a web page or a message, and passwords, PINs, codes and card or account numbers are refused. A memory
never approves anything. It lives in `memory.json.enc` in the data folder, encrypted with a key in your keychain; `[memory] enabled = false` turns it
off.

**Sharing the mouse.** While Jester is thinking you can keep using your computer. When it needs to click or
type, it waits until you've let go of the mouse and keyboard for half a second ("Waiting for you to let go
of the mouse"), acts, and puts your pointer back where you left it. Its own dark cursor with a white edge on the screen shows
where it is working. If you move the mouse, click or type *while* it is acting, it pauses; press **Resume**
on the HUD to carry on. To make any input pause it, even while it thinks, put this in the config:

```toml
[desktop]
pointer = "strict"   # "stay" leaves the pointer where Jester clicked instead of putting it back
```

**Approvals.** Before anything that sends, buys, deletes, submits, calls or changes settings, Jester stops
and asks. Only a click on **Approve** continues; if you do nothing, it cancels.

**Passwords and codes.** Jester never types passwords, PINs, one-time codes or card details. It stops and
asks you to do that step, then carries on when you press **Resume**.

**Voice** uses the key you pasted: Gemini Flash-Lite through OpenRouter (about $0.0001 for ten seconds of
speech; the quiet before and after you talk is cut off first; English, Hindi and Hinglish all work), or Gemini or Groq if that's the key you saved. The setup
window shows which one. The audio is sent to that service to be turned into text. To keep audio on your
computer, install Jester with local speech-to-text ([how](#install-with-python)).

**Tools:** let Jester work inside Chrome or Edge without your mouse, use folders you choose, connect apps and save
tasks as skills: tray icon → *Tools…*. Guide: [TOOLS.md](TOOLS.md).

**Later, and beside you:** "every morning at 9 check my email", "remind me at 6 pm to call Mum", "in the background,
find …". Tray icon → *Tools… → Schedule* lists them; tick *Start Jester when I sign in* there, as schedules run only
while Jester is open. Guide: [BACKGROUND.md](BACKGROUND.md).

**With your phone:** "on my phone, …", answers on either device, files and shared memory. Guide: [DEVICES.md](DEVICES.md).

**Settings:** tray icon → *Settings…*. Search finds any of them, and nothing changes until you press *Save*.

**The config file** is `config.toml` in `%APPDATA%\jester` (Windows), `~/Library/Application Support/jester`
(macOS) or `~/.config/jester` (Linux). `jester-cli config init` writes one with every setting explained.
Task logs live in the `logs` folder next to it (on Linux, `~/.local/share/jester`). Jester checks for expired
logs when a task starts, at most every six hours by default. The default retention is seven days.
Screenshots are saved only if you set `[log] screenshots = true`. With desktop encryption active, new log entries
and saved screenshots are encrypted even in a custom folder. Existing files keep their original format.
Without encryption both the log and JPEGs are readable. Check **Settings → Privacy** before enabling screenshots.

**From a terminal**, the `jester-cli` program next to Jester runs one task and shows each step:
`jester-cli "open notepad and write a shopping list"`. `jester-cli doctor` checks keys, models and permissions.

---

## 6. Android phone

Jester needs Android's Accessibility permission to see and control apps. Because scam apps abuse that
permission, Google Play doesn't allow apps like Jester, and in some countries (India, Singapore and others)
**Play Protect blocks installing them from a browser, a messaging app or a file manager**. If you see
*"App blocked to protect your device"*, that's why. Two ways around it:

### Option A: install from your computer over USB (recommended)

This is not blocked, and it installs updates too.

1. **On the phone:** open *Settings → About phone* and tap **Build number** seven times; you're now a
   developer. Then open *Settings → System → Developer options* and turn on **USB debugging**.
2. **On the computer:** download Google's
   [SDK Platform-Tools](https://developer.android.com/tools/releases/platform-tools) for your system and
   extract it, for example to `C:\platform-tools`. Put `jester-<version>.apk` in the same folder.
3. Connect the phone with a USB cable. On the phone, tap **Allow** on *Allow USB debugging?* (tick
   *Always allow from this computer*).
4. Open a terminal in that folder (in File Explorer, type `cmd` in the address bar and press Enter) and run:
   ```
   adb devices
   adb install jester-<version>.apk
   ```
   `adb devices` should list your phone as `device` (if it says `unauthorized`, accept the prompt on the
   phone). `adb install` prints **Success**.

**Updating:** *Settings → Check for updates* in the app opens the page of a newer version. If Android says *App not
installed*, the two were signed with different keys (see the release notes): uninstall the old one first. That deletes
its settings and keys, so have your model key at hand.

### Option B: pause Play Protect while you install

1. Open the **Play Store** → your profile picture → **Play Protect** → the gear icon → turn off
   **Scan apps with Play Protect**.
2. Install the APK from the browser or Files app (allow installing from that app when asked).
3. Turn **Scan apps with Play Protect** back on.

### Then, on the phone

1. Open **Jester**. The first screen walks you through the rest.
2. **Turn on Jester in Accessibility.** If Android says *Restricted setting*, open *Settings → Apps →
   Jester*, tap **⋮** (top right) → **Allow restricted settings**, then turn it on again.
3. Allow **notifications** (the running-task notification has the Stop button).
4. **Paste your key.** Jester checks it, loads the models and picks one, as on the computer.
5. Some phones (Xiaomi, Oppo, Vivo, Samsung) close background apps to save battery: open *App info →
   Battery* and choose **Unrestricted** so Jester isn't stopped mid-task.

Touch the screen to pause Jester; press **Stop** on the pill or in the notification, or press Volume-down
twice, to stop it.

**Hands-free on the phone.** It is off until you choose it in setup. Later, on Jester's home screen, turn on **Hands-free voice** and allow the microphone.
Then go back to any app and just talk: "Jester, open WhatsApp and message Mum that I'm on my way". A
notification, *Jester is listening*, stays while it listens; Android's green microphone dot shows too.
It works like the computer: after a task the pill says *Listening for your next task* for 30 s, so just
say the next one. Any other time start with "Jester, …". Talking while it works makes it hold its next tap;
"stop", "wait", "ruko" anywhere in a short sentence stops it, and so does **Stop task** in the notification; "thanks" puts the
pill away, and "stop listening" (or **Stop listening** in the notification) turns the microphone off.
Approvals still need a tap.
Hands-free uses the phone's own speech recognition, the way Google's Voice Access listens: free and with no
key. If the phone has your language on it (Android 12 or later), what you say stays on the phone. If not, Android's usual
recogniser (Google's on most phones) listens, and it may send everything said near the phone over the internet, also before
the wake word. Jester says so in setup, on the home screen, in the notification and on the pill. To keep speech on the phone,
download your language in Android's speech recognition settings. In *Settings → Hands-free* you can choose
**Jester's own detector** instead: a download of 55 MB, once. It listens for "Jester" and "stop" on the phone, and nothing you say
before "Jester" leaves it; what follows goes to your OpenRouter, Gemini or Groq key. It asks **Do you
also speak Hindi?**: *Yes* (44 MB more) hears "ruko" and other Hindi stop words better. To stop, say "ruko" or "stop", or tap Stop. Tap **Test my voice** to see how well it hears you. The third choice sends **every sentence** to that key, also
those without "Jester"; Jester asks for a clear yes first. A phone without a speech recogniser needs one of these two: until
you choose, hands-free stays off. All cases are in [PRIVACY.md](PRIVACY.md). An hour of talking costs a few cents. Android only lets an app open the microphone while it
is on screen, so after a restart, or if Android closed Jester, open Jester once and it starts listening
again. For the same reason, set *App info → Battery → Unrestricted* (step 5 above).

**It talks back and remembers.** While hands-free is on, Jester reads its answers, questions and approval
prompts aloud with the phone's own voice; talk over it and it stops. For Hindi answers, install a Hindi voice
in Android's *Text-to-speech* settings. Turn this off, or on also without hands-free, in *Settings → Voice
replies*. Say or type "remember that …" and Jester keeps it on the phone for later tasks; "what do you
remember?", "forget …", and *Settings → Memory → Forget all* manage it. Passwords, PINs, codes and card
numbers are never kept.

**Schedules and reminders.** "Every day at 9 check my email", "remind me in 20 minutes to check the oven". *Settings →
Schedules* lists them. On a locked phone a task waits as a notification until you tap it. Xiaomi, vivo and Oppo phones
also need **Autostart** allowed in *App info*, or alarms may not arrive. Guide: [BACKGROUND.md](BACKGROUND.md).

**With your computer.** On the home screen, **Your computer → Connect**: then "on my computer, …" works from the phone,
and you can answer the computer's questions there. Guide: [DEVICES.md](DEVICES.md).

---

## 7. A phone from your computer

With USB debugging on and the phone plugged in (Option A, steps 1–3), the computer can drive the phone with
no app installed on it:

```
jester-cli --android "open the clock and set an alarm for 7"
```

Jester finds `adb` on your PATH, in the Android SDK, or wherever `JESTER_ADB` points
(for example `set JESTER_ADB=C:\platform-tools\adb.exe`).

---

## 8. Picking a model

*Settings…* in the tray menu, then *Models*, opens the picker. At the top it says which model does which job
(**Clicker · Planner · Voice**, and the pixel finder and spoken replies), each with a **Change** button. Under
that are the Top picks, then every model OpenRouter lists, plus your installed Ollama models and the models of any
other provider whose key you saved.

- **Tabs:** All, Favourites, Frontier, Open, Uncensored, Decision, Local.
- **Filters** add up: *Smartest*, *Fastest* and *Cheapest* each mean the best quarter of the tab. *Sees screen* is
  on by default; the list says how many models it hides. When no model is in both the smartest and the cheapest
  quarter, *Smartest + Cheapest* shows the best intelligence for the price instead, and says so.
- **Speed** is labelled by where it comes from: "0.56 s measured on your connection" or "Speed rank #12 on
  OpenRouter".
- **Not rated** means OpenRouter publishes no intelligence score for the model. **Price varies** is a router.
- **Uncensored** models follow the same safety rules as every other model: Jester asks before sending, buying or
  deleting, and never types passwords.

Local, uncensored or your own models: see [AI models for Jester](MODELS.md).

Reading the list is free. Only three buttons ask a model to answer and cost money, a tiny amount shown first:
**Measure speed** (the Top picks, at most five), and in a model's details **Test this model** and, for the pixel finder,
**Test where it points**. Results are kept for
seven days. The list itself is kept for a day; **Refresh list** loads it again.

**Presets** (Instant, Fast-cheap, Instant free, Max quality, Local free) fill in the jobs. Change one job and it
becomes *Custom*, which you can name and save. After a task, Jester shows the models that really ran, with calls,
tokens and cost, and why if a fallback stepped in.

**Keys.** The *Providers* page has one row per provider, so adding a second key never touches the first. **Test**
is free and asks only that provider. In a terminal: `jester keys list`, `jester keys set groq`,
`jester keys test groq`, `jester keys remove groq`.

**On Android**, *Settings → Models* has a card for each job: clicker, planner, pixel finder and voice. Tap one for the same list with
the same tabs, filters and sorting. Tap a model for its details, then *Use as planner* (or another job), *Add as fallback* or *Test its
speed*. The top of the list shows the order the job's models are asked in. *Voice* counts when hands-free runs on Jester's own
detector or your key; Android's own recogniser needs none of these models. Only the computer has mixes saved under a name,
thinking and host settings for each job, and a choice of model for spoken replies.

**Thinking time.** Some models, DeepSeek and Qwen among them, "think" at length before every answer unless
told not to. Jester switches thinking off (or, where a model can't switch it off, keeps it to low effort),
so steps take about a second instead of ten. For one hard task, let the planner think briefly:

```
jester run --think low "plan my week in the calendar from these three emails"
```

To change it for every task, set this in the config:

```toml
[planner]
reasoning_effort = "low"   # off (default), low, high, or default (let the model decide)
```

**Profiles.** The default, **instant**, has one model (DeepSeek V4.1 Flash on OpenRouter, thinking off) do every step: the
fewest requests, so the fewest waits. Until 24 December 2026 a small decision model was asked first about every click; in most
steps the planner had to be asked after it anyway. You can still choose a clicker on the Models page: it is then asked at the
same moment as the planner, not before it. The pixel finder is only asked when an app doesn't list its buttons.
**Any model that sees can be the pixel finder** after *Test where it points*: models write positions in different ways, and the
test (three drawn pictures, twice at most, nothing of your screen) finds out which way this one uses.
**Jester 0.5.0 (fast)** (*Models → Preset*, `jester models --preset jester-0.5`, or *Settings → Models → Presets* on Android) goes back to
exactly the models version 0.5.0 used, and clears thinking, host and length settings you changed. `instant-free` uses free models
for trying it out; they are rate-limited. `jester models --refresh` checks each profile model's price and
whether it can see images against OpenRouter's live list.

---

## 9. Troubleshooting

| Problem | Try |
|---|---|
| Each step takes many seconds | Update to the latest Jester (older builds let models think at length). Then press **Measure speed** in *Settings → Models* and pick the quickest. |
| *No model is set up yet* | Open *Settings…* from the tray, then *Providers*, and paste a key. |
| *OpenRouter rejected this key* | Copy the key again from openrouter.ai/keys; make sure nothing else was pasted with it. |
| Setup says the account has no credits and picks the free model | Add credit at openrouter.ai/credits, then reopen setup. |
| Voice says it needs a key | Paste an OpenRouter, Gemini or Groq key in setup. |
| Voice: *microphone library is missing* (Linux) | `sudo apt install libportaudio2` |
| Voice: *I didn't catch that* | Check Windows *Settings → System → Sound → Input*: the right microphone, and its level moves when you talk. Jester now keeps quiet speech instead of trimming it away, and asks a second speech model before giving up. |
| Hands-free does something you didn't say (for example opens the alarm) | Early 0.2.0 test builds let the speech model invent a command from background noise; install the latest build. Check the pill: it shows the words it heard before it acts. Say "stop" or "ruko" to stop a wrong task. In a very noisy room, raise the bar with `pause_s = 0.9` or keep the wake word on. |
| Android hands-free stops reacting after a task | Open Jester and tap **What Jester heard** under *Hands-free voice*: it lists what the microphone picked up and why Jester did or didn't act. *Jester can't hear you* means another app has the microphone or Android paused it; Jester reopens the microphone by itself after every task and whenever it goes silent. While a video or music plays, start with "Jester, …". Battery must be *Unrestricted* (step 5). |
| Hands-free starts tasks from the TV or a call | Keep the wake word on (`wake_word = "jester"`, the default). To stop it right away, say "Jester, stop listening" or untick **Hands-free listening** in the tray. |
| Jester pauses by itself | It paused because you used the mouse or keyboard while it was acting. Press **Resume**. |
| Clicks land in the wrong place | Check that display scaling is the same on all monitors, or set `monitor = 1` under `[desktop]`. |
| The phone and the computer don't find each other | See [If it doesn't connect](DEVICES.md#if-it-doesnt-connect). |
| A schedule didn't run | Desktop: Jester must be open and the computer awake; *Tools… → Schedule* shows what happened last time. Android: allow notifications, and on Xiaomi, vivo and Oppo *Autostart* and *Battery → No restrictions*. |
| Android: *App blocked to protect your device* | Install with ADB ([Option A](#option-a-install-from-your-computer-over-usb-recommended)). |
| Android: *App not installed* | Uninstall the older Jester first (different signing key). |
| Android: Accessibility switch is grey | *App info → ⋮ → Allow restricted settings*. |

---

## Install with Python

For a Mac, for local speech-to-text, or to change the code. You need Python 3.11 or later. **Don't install the package called `jester`
from PyPI: it is another project.** Each command below installs ours.

**From a copy of the code**, with [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/Projectmonetspace/Jester && cd Jester
uv sync --all-packages                  # add  --extra voice  for speech-to-text on your computer
uv run jester setup
```

**With pip, from the release files:**

```bash
pip install https://github.com/Projectmonetspace/Jester/releases/download/v0.11.1/jester_core-0.11.1-py3-none-any.whl https://github.com/Projectmonetspace/Jester/releases/download/v0.11.1/jester-0.11.1-py3-none-any.whl
```

**The same, with speech-to-text on your computer:**

```bash
pip install https://github.com/Projectmonetspace/Jester/releases/download/v0.11.1/jester_core-0.11.1-py3-none-any.whl "jester[voice] @ https://github.com/Projectmonetspace/Jester/releases/download/v0.11.1/jester-0.11.1-py3-none-any.whl"
```

Always give both files in one command. On Linux, voice also needs `sudo apt install libportaudio2`. These commands were tested on Linux
with Python 3.12.

## Check a download

Every file since 0.6.0 comes with a signed proof of where it was built. With the [GitHub CLI](https://cli.github.com/):

```bash
gh attestation verify jester-0.11.1-windows-x64-setup.exe --repo Projectmonetspace/Jester
```

The checksums are in `SHA256SUMS-desktop.txt` (Windows and Linux), `SHA256SUMS-macos.txt` and `SHA256SUMS.txt` (Android) on the release.

---

Still stuck? `jester-cli doctor` prints what works and what doesn't; include its output (it never shows
keys) when you open an issue.

## Related

- [Using Jester: voice, shortcuts, quick commands](USING.md)
- [AI models for Jester](MODELS.md)
- [Common questions](FAQ.md)
- [Security](../SECURITY.md)

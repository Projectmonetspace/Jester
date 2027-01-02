Jester 0.14.4: a button that gives your connected programs the whole computer, if you want that. And help for them when they are stuck.

[Downloads](#downloads) · [Setup](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/docs/SETUP.md) · [Connect a program](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/docs/PHASE-6.md)

## What’s new in 0.14.4

Full access now really can mean the whole computer, if you say so, and a connected program that is stuck can help itself.

- **Restart as administrator**, next to Full access under Tools → External agents → Manage (Windows). Windows asks you, then Jester starts again with these rights, and your connected programs can also use Task Manager, installers and other windows of administrators. It lasts until you quit Jester. Programs that Jester opens in that time get the same rights, and the page says so.
- **The Tools window can be minimized and made full-screen.** It, Settings and the setup window fit your screen, so **Done** is no longer behind the taskbar.
- **A guide for connected programs.** When Codex or Claude Code doesn't know how to go on, it can read [how Jester is used and what each error means](https://github.com/Projectmonetspace/Jester/blob/main/spec/agent-guide.md): on the web, or from Jester itself without the internet.
- **Report a problem.** The connected program can write the report for you, or you open it under “Something doesn't work?”. You read it, change it, and send it on GitHub yourself. Nothing is sent without you, and a connected program can't press anything in Jester's own windows.
- **After an update Codex may not find a new tool.** It keeps the list of tools that a conversation began with. Jester now tells it what to say to you: close it, open it again, start a new conversation.
- **No needless questions in documents.** Enter in a spreadsheet with a “Share” or “Comment” button was taken for sending, and the Format menu for formatting a disk.
- **Linux:** LibreOffice Calc no longer freezes while a program looks at a sheet, and sheets are read about twice as fast. Without a compositor the screen could go black for up to three seconds; fixed. The same letter twice arrives twice: a height of 599.1 was written as 59.1. A folder that belongs to another account no longer stops every app from opening.

**How it was tried:** the button, the report window and the hand-over from one Jester to the next on GitHub's Windows 11 and Windows Server machines. All tests on Windows, macOS, Linux and Android. And one big task by a real Claude Code through Jester on Linux, [recorded in one piece](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/docs/PHASE-6.md#one-big-task-recorded).

**Not checked** — Windows' own question after the button (those machines are administrators already and aren't asked), and this version by hand on a real PC, Mac or phone.

**From 0.14:** tray icon → **Check for updates…**, or install this version over it. Settings, keys and connections stay. **Then close each connected program and open it again:** it learns about new tools only when it starts.

**From 0.13 or older:** the same, then open **Tools → External agents** and press **Replace old entry** for each program you had connected.

### New in 0.14.3

Connected programs can ask Jester what slows your computer down, and Task Manager can be minimized, brought back and closed. [Everything in 0.14.3](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/CHANGELOG.md)

### New in 0.14.2

Connected programs know by themselves that they can see your screen and use the cursor, Calculator and other Store programs are found by the name you see, and one step shows the desktop. [Everything in 0.14.2](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/CHANGELOG.md)

### New in 0.14.1

An old connection of Codex, Claude Code or another program is replaced with one click, also in a project folder, and **Manage** can be read again. [Everything in 0.14.1](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/CHANGELOG.md)

### New in 0.14.0

Codex, Claude Code, Cursor, OpenCode and OpenClaw can use your computer through Jester: see the screen, click, type, and check the result. You connect each once, then one click renews access, and no configuration is copied any more. **The screen is off until you turn it on**, per program. **Settings → Providers → Use for everything** lets one provider do every job it can, and nothing goes to another. If your speech model fails, Jester no longer goes on to another company's by itself. [Everything in 0.14.0](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/CHANGELOG.md) · [How it was measured, with all failures](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/docs/V0.14.md)

### New in 0.13.0

Sums, opening programs, windows, one web address and plain file work need no AI model, and three buttons decide how often Jester asks you when a program uses it. [Everything in 0.13.0](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/CHANGELOG.md).

### New in 0.12.2

"Close the tab" closes one tab; before, it could close every tab in your browser. External agents shows the steps to connect each program. [Everything in 0.12.2](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/CHANGELOG.md).

### New in 0.12.1

0.12.1 closed a gap in the questions Jester asks: a step you had approved once could be repeated in the same task without a question. It also keeps local models with Ollama from losing part of your request, and reacts faster to voice. [Everything in 0.12.1](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/CHANGELOG.md).

### New in 0.12.0

- **On the phone:** a small model that answers without internet, and schedules that wait for a place or a notification.
- **On the computer:** several tasks from one request, lists of businesses in Excel checked on their own websites, sign-in with OpenRouter or a ChatGPT plan, a morning briefing, and updates inside Jester that go back if the new version doesn't start.
- **On both:** a history that you can share and delete, and a question before another company gets your work.

Most of it is off until you turn it on. [Everything in 0.12.0, and what is not checked](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/CHANGELOG.md).

**Coming from 0.11.0 or older?** 0.11.1 closed another gap, in the question Jester asks before it sends or deletes.

### Also available since 0.8.0

- **Parallel Tasks.** Say “Jester, in the background, find bike shops in Pune”, then “Jester, open Firefox”.
  The search continues in Chrome or Edge. One task at a time controls the desktop mouse and keyboard.
- **Swarm.** Say “Jester, swarm” for instructions. Give a first task and a second task within 90 seconds of each prompt.
  Both start together. Say “Jester, swarm status” or “Jester, stop swarm”. The tabs share browser sign-ins.
  Each task makes its own model calls and both count toward your daily limit.
- **Android.** Update both devices. Open **Your computer → Parallel tasks** or use voice. Your paired computer runs the tabs.
- **Local minimize.** Try “Jester, minimize Chrome”. Jester can minimize existing windows on Windows, macOS and Linux X11
  without asking a planning model. Android handles the foreground app. Your voice service may still transcribe the command.

### How to get started

Connect or reload the Jester extension in Chrome or Edge. Use Act mode, turn on Stay ready, then open **Tools → Parallel tasks**.
For the spoken examples, enable hands-free voice. You can also type the tasks.

Swarm is off by default. It requires at least four logical processors, 7.5 GiB usable RAM and 3 GiB available.
It stays off on Pentium and Celeron computers or if the check fails. You can still use one background task.

### Watch two real runs

[Check museum admission and Friday hours](https://raw.githubusercontent.com/Projectmonetspace/Jester/v0.9.0/docs/hud/jester-museums.mp4) ·
[Find Python package installation commands](https://raw.githubusercontent.com/Projectmonetspace/Jester/v0.9.0/docs/hud/jester-packages.mp4)

Both silent recordings show typed commands on Linux. In a separate pre-release test, two live museum lookups took
**7.104 seconds median** together across five runs, from the first Swarm browser request to the last desktop result.
We used Chromium and DeepSeek via OpenRouter, with a lower CPU threshold for the test machine. This excludes speech
and initial planning. [Read the method](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/docs/SWARM-BENCHMARK.md)
or [see all 21 development attempts, including a failure and retry](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/docs/data/swarm-2026-12-27.csv).

[Windows folder timings](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/docs/RESULTS.md#windows-folder-performance) · [Changelog](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/CHANGELOG.md)

## Downloads

<!-- files:downloads -->
| File | For |
|---|---|
| `jester-<version>.apk` | Android 11 or later. Open it on the phone; if Play Protect blocks it, run `adb install jester-<version>.apk` from a computer |
| `jester-<version>-windows-x64-setup.exe` | Windows 10/11. Run it; it installs for your user only |
| `jester-<version>-windows-x64.zip` | the same without installing: unzip, then open `Jester\Jester.exe` |
| `jester-<version>-macos-arm64.dmg` (or `.zip`) | Macs with Apple silicon (macOS 12 or later). Drag Jester to Applications |
| `jester_<version>_amd64.deb` | Ubuntu 22.04 or later, Debian 12, Mint 21, with X11: `sudo apt install ./jester_<version>_amd64.deb` |
| `jester-<version>-linux-x64.tar.gz` | other Linux with X11. Unpack, then run `Jester/Jester` |
| `jester-*.whl`, `jester_core-*.whl` | Python 3.11+: `pip install jester_core-*.whl jester-*.whl`, then `jester setup` |
<!-- /files:downloads -->

## First run

Open Jester and paste an **OpenRouter** key (`sk-or-…`, from openrouter.ai/keys) or a **Gemini** key
(`AIza…`, free tier, from aistudio.google.com/apikey). Jester checks the key, loads the models and picks
one for you. It shows the recommended, fastest (timed on your key), cheapest, smartest and free models;
choose another any time. On the desktop: tray icon → *Settings…* → *Models*. On Android: Settings → *Models*.
Without OpenRouter credits, Jester picks a free model (daily request limit).

Desktop: **Ctrl+Alt+J** opens the command bar, **Esc Esc** stops. In a terminal, `jester-cli` (in the
same folder, or inside `Jester.app/Contents/MacOS/`) is the `jester` command.

## These builds are not signed yet

<!-- files:first_run -->
- **Windows:** SmartScreen may warn. Choose *More info* → *Run anyway*. <!-- needs: jester-<version>-windows-x64.zip -->
- **macOS:** the first open is blocked. Open System Settings → Privacy & Security → *Open Anyway*, or run
  `xattr -dr com.apple.quarantine /Applications/Jester.app`. Then allow Jester under *Accessibility*,
  *Screen Recording* and *Input Monitoring*. <!-- needs: jester-<version>-macos-arm64.dmg -->
- **Linux:** if Qt reports a missing `xcb` plugin, install `libxcb-cursor0`; for voice, `libportaudio2`. Wayland sessions are limited;
  use an X11 session. <!-- needs: jester-<version>-linux-x64.tar.gz -->
- **Android:** if it says *App not installed*, the Jester on your phone was signed with another key (every version up to
  0.5.0 was signed with a throwaway one). Uninstall it first; that also deletes its saved key and settings. Not on Google Play by design (it restricts Accessibility apps). <!-- needs: jester-<version>.apk -->
<!-- /files:first_run -->

Voice in the downloads sends your speech to the service of the key you saved (OpenRouter, Gemini or Groq)
to turn it into text. To keep audio on your computer, install from Python with local speech-to-text
([how](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/docs/SETUP.md#install-with-python)). Earlier versions are in use on Windows and on Android phones; macOS has not
been tried by hand yet. Please report what you find.

<details>
<summary>Earlier releases through 0.7.1</summary>

## What's new in 0.7.1

A speed update, made with small Windows computers in mind. The numbers are from a Windows 10 laptop with 2 processors, 0.7.0 against the
new version, without the time the AI model takes.

- **The first action comes sooner:** after 1.3 seconds instead of 1.6 for the first task, and 0.7 instead of 0.8 for the next ones.
- **Less waiting between two actions:** 1.1 seconds instead of 1.2. Filling in a field and checking it takes 1.1 seconds instead of 2.0.
- **Windows: a slow window is no longer seen as empty.** When a window took longer than 0.8 seconds to answer, Jester saw only some of its
  buttons, or none. On that laptop this happened in 6 of 10 looks at a folder window; now it saw all 205 controls in 10 of 10.
- **The pill needs less than half the processor time** while Jester thinks and works.
- **Folders:** finding files by name is about 2.5 times as fast, and listing a folder with 1,000 files almost 10 times.
- **What it costs:** 7 to 10 MB more memory at most, and about half a second of work in the background once after each start.

What Jester may do, when it asks you, and what it hides or sends are the same as before. The Android app is the same as 0.7.0, apart from
its version number.

Measure it yourself: [bench/README.md](https://github.com/Projectmonetspace/Jester/blob/v0.7.1/bench/README.md#using-the-computer-speed-without-a-model).

## What's new in 0.7.0

- **One model does every step**, instead of a small one that clicks and a larger one that plans. In our own benchmark on simulated
  screens, 60 of 60 runs passed, in 4 seconds and for $0.0002 a task on average (0.6.2: 49 of 60, 5.5 s, $0.0003; the benchmark was
  corrected in a few places between the two).
- **Your device listens for "Jester" itself.** Up to 0.6.2, hands-free on the desktop sent every sentence to your speech model to look for the
  name. Now a small detector on your computer does that, and no sound leaves it before "Jester". The pill, the tray and the
  notification say when sound can go out and to whom. On Android the same detector is a download you can choose (55 MB).
- **Hands-free is your choice.** A new install starts with a key to hold, and setup asks. If you used Jester before, it stays on.
- **It shows "Listening…" while you still speak**, as soon as it hears its name, and gets the connection ready meanwhile.
- **Preset "Jester 0.5.0 (fast)"** on the Models page and in the phone's settings: exactly the models that version used, voice included.
- **Setup asks whether you also speak Hindi.** With *Yes* (44 MB, once), "ruko" and "ruk jao" are heard better.
- **To stop, say "ruko" or "stop", or press Esc twice.** "bas" works too, but about one in five is missed.
- **A new look**, the same on the desktop, the phone and in the browser: near-black, white and silver, with three silver balls as the
  icon. Each state has its own sign, motion and words; amber, green and red only mean "asks you", "done" and "error". It is always
  dark: the old light theme is gone, and `theme` in your config file does nothing. Your keys and other settings stay.
- **Settings for everything**, on their own pages: Behaviour, Appearance, Shortcuts, Privacy, Safety and Advanced, and more on Voice.
  Each has one line that explains it, a way back to the default, and a search over all of them. Changes wait for *Save*. New: your own
  instructions and rules per app, extra stop words and spellings of your wake word, microphone and speaker, where the pill sits and
  how big it is, *No limit*, start with the computer, a daily look for updates (off), and export and import without keys.
  `jester config list`, `get`, `set` and `reset` do the same in a terminal. The safety rules are shown there with a lock: nothing,
  your own instructions included, turns them off.
- **You have 10 seconds to answer an approval**, not 5, and 20 when there is a text to read. No answer still means no.
- **Test my voice** (setup → *Voice*) counts how many of your own "Jester" and stop words are heard. Nothing is sent or saved.
- **More buttons ask before they are pressed.** Of 184 risky buttons the old rules didn't know, 95 passed unless the AI model itself
  said they were risky; now 9 do. New: buttons that are only a picture ("🗑"), that programs call `ic_delete` or `btnPay`, and everyday
  words such as "Withdraw", "Close account" or "Deploy". A button without any name is looked at first, or you are asked.
- **Text that gives orders to AI assistants** is recognised in 13 languages, also with hidden or look-alike letters. Approval cards then
  warn you, and a web address you never named needs your OK.
- **Sensitive text is hidden before it goes to an AI model:** card and ID numbers, one-time codes, PINs, written passwords and keys, in
  the words and on the picture. *Settings → Privacy* turns it off. A filter, not a promise: see the README.
- **Memory, tasks, schedules, skills, logs and the command history are encrypted** with a key in your keychain or the Android Keystore.
  What you have is taken over at the first start. Before you go back to an older version, turn it off in *Settings → Privacy*.
- **Jester checks for itself.** It reads back what it typed and doesn't press Enter if the box shows something else. "Done" needs
  words on the screen that weren't there before; after a send, purchase or deletion it tells you when it couldn't confirm it.
- **Nothing you approved happens twice by accident.** An approved step is written down before it is done, so after a crash Jester knows
  it may have happened. If the same step comes up again, the card says you already approved it.
- **Spending limits hold with several tasks at once.** The most a call could cost is set aside before it is sent, for all tasks and
  programs together, and replaced by the real cost afterwards. Calls you stopped, replies that got lost and replies without a token
  count are no longer counted as free.
- **Your phone reaches your computer away from home**, if you turn it on (*Settings → Behaviour*). It goes through your own private
  network, such as Tailscale, or your own address; there is no Jester server ([how](https://github.com/Projectmonetspace/Jester/blob/v0.7.0/docs/DEVICES.md#away-from-home)).
- **Word, Excel, PowerPoint and PDF files:** Jester makes them, reads them and changes them inside the folders you allow. It asks
  before it changes a file, and the old one stays in its bin for 30 days. Workbooks with charts, pivot tables, macros or pictures are
  read but not changed, because those would be lost; the words of an existing PDF can't be changed.
- **Background work in Windows programs:** "in the background, in Notepad, …" works in a program that is open, without your mouse,
  keyboard or the window in front ([what it can and can't do](https://github.com/Projectmonetspace/Jester/blob/v0.7.0/docs/BACKGROUND.md#in-a-windows-program)).
- **Faster start of each task.** Speech, the models and the next task use one connection that stays open for a minute, and it is made
  while you are still talking or typing. `jester measure` shows how fast Jester starts on your computer and what it uses while it waits.
- **A busy model or a dropped connection** is tried again after 2, 5 and 10 seconds instead of ending the task. Stop, or your own mouse,
  now also ends a long text half-way.
- **Windows: text boxes with several lines are really cleared.** Many ignore Ctrl+A, so new text landed behind the old. If a box still
  shows the old text, Jester now notices.
- **A rare crash** at the start of a task is fixed.
- **Linux: clicks no longer get lost under the pill.** On Xfce, Jester's own window could swallow a click, so a text landed in the field
  before. Clicks go through now, and on every system that lists its fields Jester checks which one the text landed in.
- **Linux: apps made with GTK 4 work**, such as GNOME's Calculator. They report every button at the corner of the screen; Jester now
  works out where the window is.
- **Settings no longer keep memory** each time you open and close them (about 37 MB a time before).
- **Your own server without a key** works as soon as you name it, and counts as free.
- **Long links that delete or buy ask first**, in all seven languages.
- **Likely passwords and keys in a Linux terminal are hidden** in the text that goes to your model. A screenshot still shows them.

How well it hears you, and what goes where: [docs/PRIVACY.md](https://github.com/Projectmonetspace/Jester/blob/main/docs/PRIVACY.md).

### Known limits of hands-free

- In recordings of real voices "Jester" was heard about 19 times in 20. Voices with an Indian accent were not in them: please use *Test my voice*.
- Ordinary talk woke it about twice an hour. That one sentence is then sent, and ignored.

## What's new in 0.6.2

A safety update, for the desktop and for Android. Please install it: earlier versions could send a message, or press a delete
or buy button in another language, without asking you.

- **A line break never sends a message by itself.** A text of several lines went into a chat as Enter presses, so it could be
  sent half written. Now the lines are typed with Shift+Enter, or put in without any key, where that is known to be safe
  (WhatsApp, Telegram, Slack, Discord, Teams, Messenger, Gmail, Outlook…). Anywhere else that Enter may send, Jester asks first.
- **"Type and send" is two steps.** Jester types, looks at the screen again, and then checks Enter on its own. If another app
  came to the front meanwhile, it doesn't press Enter.
- **Enter in a message, reply, comment or chat box always asks**, also when no Send button is on the screen (WhatsApp shows a
  microphone until you type). Search boxes and address bars still don't ask.
- **Approvals work in seven languages.** Buttons and tasks to send, call, delete, buy, submit or change settings are recognised
  in English, Hindi (both scripts), Spanish, French, German, Portuguese and Arabic, with or without accents. A word that also
  means something in English, or is a name ("llama", "Doe", "active"), counts only in a sentence of that language. Links and
  tabs that only name a page ("Wissen", "3 Antworten") don't ask.
- **The approval card shows what you approve.** For a message: the start of the text, and who gets it if the screen says so. For
  a terminal: the whole command, and you are asked before anything is typed. If you decline, nothing is left there. For Enter on
  its own, the card shows the command that waits, or says that Jester can't read it.
- **Alt+S asks in Outlook**, where it sends the mail.
- **A button Jester can't read** gets an approval card when it is beside a message box, or on a checkout or delete screen.
- **The AI model can add an approval, never take one away.** Before, a delete it called "submit" was judged as a submit.

**Android:** install 0.6.2 over the version you have; your key and settings stay.

### Known limits

- The translations were not checked by native speakers. If a button should ask and doesn't, or asks for nothing, please tell us.
  You can add words yourself: `extra_risk_words` in the config.
- In a language outside the seven, only common words are known. Away from a message box, a checkout or a delete question, such
  a button is pressed without asking.
- Jester can read what waits in a terminal on Linux, in terminals that support accessibility (GNOME, Xfce…). On Windows, on
  macOS and in xterm the card says that it can't. Where it can, the last lines also go to your AI model, as the screenshot does.
- Who gets a message is on the card only when the screen says it clearly.
- A button drawn as a picture, which the system doesn't list at all, is judged only by what the model says it does.
- In a chat app Jester doesn't know, if the message box has no name and no Send button is visible, Enter can send without asking.
- In a chat app Jester doesn't know, a text of several lines asks before it is typed. If you approve, the app may send it at a
  line break.
- Enter in an online document that shows a Share, Reply or Comment button may ask for approval, or be refused.
- The model decides the steps, so a task that worked once can still go differently the next time.
- Tested automatically, and with two real AI models on simulated screens and a virtual Linux desktop; not yet by hand in the
  real WhatsApp, Slack, Outlook or Gmail.

## What's new in 0.6.1

Fixes only. Jester did ten everyday tasks with a live model on a Linux desktop (a sum, a note, renaming and moving files, a
web form…). What went wrong is fixed, and all ten now work, for about one US cent together.

**Safer, on the desktop and on Android**

- **Enter asks before it sends a message**, also when Jester presses it as a key of its own, and also in a message box without
  a name. If your task didn't ask to send anything, it is refused. Address bars and search boxes don't ask.
- **A long text is never replaced by accident.** Changing one word could wipe the rest of a long file, because Jester had seen
  only the start of it. Now it changes just that part, unless you asked to replace everything.
- **It asks before running a command in a terminal and before replacing a file that is already there.**
- More kinds of fake instructions inside pages and files are recognised and ignored.

**Fixed on the desktop and on Android**

- Small changes, and changes that appear late, now count as "it worked", so steps are no longer repeated for nothing.
- A position the model writes in an unusual way is read correctly, or refused. Before, it could hit the wrong file.
- Jester keeps its plan, and what it has read, when a series of steps ends early.

**Fixed on the desktop**

- A typed web address opens that page, not another one the browser filled in.
- Clicking a menu opens that menu, not the one under your own mouse pointer.
- Jester no longer pauses because of its own typing, clicks and drags.
- A rare crash when the pill moved out of the way.
- If a file is first saved in the wrong folder, Jester saves it in the right one and tells you where the extra copy is.
- Open windows are found by their title or app, also when they are minimised.
- Linux: clicks and the screen work without a compositor, and typing reaches terminals too.

**Android:** if you have 0.6.0 from this page, install 0.6.1 over it; your key and settings stay.

### Known limits

- A line break in typed text could send a message without asking. Fixed in 0.6.2.
- Enter in an online document that shows a Share, Reply or Comment button may ask for approval, or be refused.
- The model decides the steps, so a task that worked once can still go differently the next time.
- The ten tasks were done on Linux only. These fixes are covered by automated tests on Windows, macOS and Android, but not yet
  tried by hand there.

## What's new in 0.6.0

- **Your computer and your phone work together.** Connect them once with a code (computer: tray → **Tools… → Phone**; phone:
  **Your computer**). Then "on my phone, open WhatsApp" works on the computer and "on my computer, find the invoice" on the
  phone. "Continue this on my phone" hands a task over. Questions and approvals show on both, and your tap on either
  counts. What you ask Jester to remember is shared, and files go both ways. The two talk directly on your own network,
  encrypted, with no account and no server. [Guide](https://github.com/Projectmonetspace/Jester/blob/v0.6.2/docs/DEVICES.md).
- **Fixed: scheduled tasks on Android did not run in 0.5.0.** They stopped at once with "Settings problem". Reminders were
  not affected.
- **Installers:** a setup file for Windows (no administrator password), a disk image for macOS, and a `.deb` for Debian,
  Ubuntu and Mint.
- **Check for updates…** in the tray menu, in the Android settings, and `jester update`. Jester asks GitHub only when you
  click, and never installs by itself.
- Every file comes with a signed proof of where it was built: `gh attestation verify FILE --repo Projectmonetspace/Jester`.

Not tried by hand yet: the phone link between a real phone and a computer over Wi-Fi (it is tested with the real app on a
simulated phone), and all of this with a live model.

## What's new in 0.5.0

- **Schedules and reminders**, on the desktop and on Android, in English, Hinglish and Hindi: "every morning at 9 check
  my email", "remind me at 6 pm to call Mum", "in 20 minutes …". They survive a restart, retry when something fails,
  and never run twice. Before a task takes your screen, a ten-second countdown lets you skip it. A locked phone waits
  for your tap. On the desktop also "when a new file appears in Downloads, …".
  [Guide](https://github.com/Projectmonetspace/Jester/blob/v0.6.2/docs/BACKGROUND.md).
- **Background tasks (desktop).** "In the background, find the cheapest flight to Goa": Jester works in a browser tab of
  its own while you keep the mouse, the keyboard and the screen. Needs the browser extension.
- **A second screen (Linux).** "On virtual, …" works on a hidden screen; `[workers]` in the config adds another Linux
  computer over SSH.
- **Start Jester when you sign in:** tray → **Tools… → Schedule**.
- Sending, buying and deleting still wait for your click, also in schedules and in the background.

Not tried by hand yet: schedules on Windows, macOS and a real phone, a worker on a second computer, and all of this with
a live model.

## What's new in 0.4.1

- **Fixed: the desktop app of 0.4.0 closed with an error as soon as it was started.** If you have 0.4.0 on Windows,
  macOS or Linux, replace it with this version. Your settings and keys stay. The Android app is not affected.

## What's new in 0.4.0

- **Jester works inside your browser.** Connect Chrome or Edge once (tray → **Tools… → Browser**) and Jester uses
  the page itself: it clicks, types and scrolls without moving your mouse, reads whole pages, opens addresses and
  switches tabs. It talks only to Jester on your computer, only while a task runs, and never reads or fills
  passwords, card numbers or codes. [How to set it up](https://github.com/Projectmonetspace/Jester/blob/v0.6.2/docs/TOOLS.md).
- **Skills.** When a task went well, say "save this as a skill called weekly report". Next time just say "weekly
  report". On the desktop and on Android, in English, Hinglish and Hindi. Sending, buying and deleting still ask.
- **Files.** Choose folders Jester may use (tray → **Tools… → Folders**): it finds, reads, writes and sorts files
  there and nowhere else. Replacing or deleting asks first, and removed files are kept for 30 days.
- **Connections.** Add MCP servers to connect other apps (tray → **Tools… → Connections**). Every use asks you first.
- **Android catches up:** the daily spending cap ($1.00 by default), "resume" after a crash, and a check that "done" is really on the
  screen.

Not tried by hand yet: the extension in Chrome or Edge on Windows and macOS (it is tested in Chromium on Linux), and
these tools with a live model.

## What's new in 0.3.0

- **Jester remembers what you tell it.** Say or type "remember that my sister is Priya", "keep in mind I'm
  vegetarian" or "yaad rakho ki mera office Andheri mein hai", and later tasks use it ("text my sister I'm
  late"). "What do you remember?" lists it, "forget …" removes it; on the desktop `jester memory` too, on
  Android *Settings → Memory*. It stays on your device in a plain file. Only your own words are kept, never
  text from a web page or a message, and passwords, PINs, codes and card or account numbers are refused. A
  memory never approves anything and never lets a task do more than you asked.
- **Jester talks back.** With hands-free on, answers, questions and approval prompts are read aloud with the
  voices your device already has: free, offline, no download. Start talking and it stops; it recognises its
  own voice, so the speakers aren't taken for you. Hindi answers use a Hindi voice when one is installed.
  Desktop: `[voice] speak = "auto" | "always" | "never"`; Android: *Settings → Voice replies*.
- **Answers in your language.** The model is asked to answer in the language you used.

## What's new in 0.2.1

- **Choose the mode on the desktop.** The setup window now has a **Mode** list (instant, instant-free,
  fast-cheap, local-free, max-quality). Configs made by 0.1 were stuck on fast-cheap; they move to instant
  by themselves, unless you picked a mode yourself.
- **The pill gets out of the way.** When Jester needs to tap or click something under its own pill, the
  pill moves to the other edge of the screen first, or lets the touch through. On Android a one-line field
  is now replaced, not added to.
- **Screenshots stay off disk.** On the desktop and on Android, the step log keeps text only, for 7 days, then deletes itself. Saving
  screenshots is opt-in (`[log] screenshots = true`), and password fields are blacked out when you do.
- **Keys never land in a plain file without asking.** With no system keychain, a key is kept for the
  session only unless you agree to a private file. Keys saved in a file by 0.1 move into the keychain.
- **Desktop: spending limits are enforced before each request**, not after: a daily cap (`max_daily_usd`, $1.00 by
  default) on top of the per-task cap, and a model with no known price is counted at a cautious estimate.
  Speech-to-text counts too.
- **Crash recovery (desktop).** If Jester closes in the middle of a task, it says so next time. "Resume" carries on
  and never repeats a send, submit, buy or delete you already approved; "forget it" drops it. Queued tasks
  are kept too.
- **Your words set the scope.** Sending, calling, deleting or buying is blocked unless your task asked for
  it; other risky steps that your task didn't mention carry a "Not part of your task" warning on the
  approval card. On the desktop and on Android. You can block actions or apps for good in `[safety]`.
- **"Done" is checked (desktop).** The model must point at words on the screen that show it worked, and Jester looks
  for them. If they aren't there it gets one more try; then it tells you it couldn't confirm the result.

## Since 0.1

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
- **Setup guide** for every system: [docs/SETUP.md](https://github.com/Projectmonetspace/Jester/blob/v0.7.1/docs/SETUP.md).

</details>

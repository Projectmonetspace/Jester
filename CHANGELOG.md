# Changelog

What changed in each version of Jester, newest first. Downloads are on the
[Releases page](https://github.com/Projectmonetspace/Jester/releases).

## Not released yet

- Messages about missing parts now show commands that install Jester. Before, they named a package on PyPI that belongs to another
  project.
- New guides: [common questions](docs/FAQ.md), [AI models](docs/MODELS.md), [using Jester](docs/USING.md),
  [test results](docs/RESULTS.md) and [comparison](docs/COMPARISON.md).

## [0.6.2](https://github.com/Projectmonetspace/Jester/releases/tag/v0.6.2) (2026-12-22)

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

### Known limits of 0.6.2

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

## [0.6.1](https://github.com/Projectmonetspace/Jester/releases/tag/v0.6.1) (2026-12-22)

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

### Known limits of 0.6.1

- A line break in typed text could send a message without asking. Fixed in 0.6.2.
- Enter in an online document that shows a Share, Reply or Comment button may ask for approval, or be refused.
- The model decides the steps, so a task that worked once can still go differently the next time.
- The ten tasks were done on Linux only. These fixes are covered by automated tests on Windows, macOS and Android, but not yet
  tried by hand there.

## [0.6.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.6.0) (2026-12-22)

- **Your computer and your phone work together.** Connect them once with a code (computer: tray → **Tools… → Phone**; phone:
  **Your computer**). Then "on my phone, open WhatsApp" works on the computer and "on my computer, find the invoice" on the
  phone. "Continue this on my phone" hands a task over. Questions and approvals show on both, and your tap on either
  counts. What you ask Jester to remember is shared, and files go both ways. The two talk directly on your own network,
  encrypted, with no account and no server. [Guide](docs/DEVICES.md).
- **Fixed: scheduled tasks on Android did not run in 0.5.0.** They stopped at once with "Settings problem". Reminders were
  not affected.
- **Installers:** a setup file for Windows (no administrator password), a disk image for macOS, and a `.deb` for Debian,
  Ubuntu and Mint.
- **Check for updates…** in the tray menu, in the Android settings, and `jester update`. Jester asks GitHub only when you
  click, and never installs by itself.
- Every file comes with a signed proof of where it was built: `gh attestation verify FILE --repo Projectmonetspace/Jester`.

Not tried by hand yet: the phone link between a real phone and a computer over Wi-Fi (it is tested with the real app on a
simulated phone), and all of this with a live model.

## [0.5.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.5.0) (2026-12-22)

- **Schedules and reminders**, on the desktop and on Android, in English, Hinglish and Hindi: "every morning at 9 check
  my email", "remind me at 6 pm to call Mum", "in 20 minutes …". They survive a restart, retry when something fails,
  and never run twice. Before a task takes your screen, a ten-second countdown lets you skip it. A locked phone waits
  for your tap. On the desktop also "when a new file appears in Downloads, …".
  [Guide](docs/BACKGROUND.md).
- **Background tasks (desktop).** "In the background, find the cheapest flight to Goa": Jester works in a browser tab of
  its own while you keep the mouse, the keyboard and the screen. Needs the browser extension.
- **A second screen (Linux).** "On virtual, …" works on a hidden screen; `[workers]` in the config adds another Linux
  computer over SSH.
- **Start Jester when you sign in:** tray → **Tools… → Schedule**.
- Sending, buying and deleting still wait for your click, also in schedules and in the background.

Not tried by hand yet: schedules on Windows, macOS and a real phone, a worker on a second computer, and all of this with
a live model.

## 0.4.1 (2026-12-22)

No release of its own; the fix is in 0.5.0 and later.

- **Fixed: the desktop app of 0.4.0 closed with an error as soon as it was started.** If you have 0.4.0 on Windows,
  macOS or Linux, replace it with this version. Your settings and keys stay. The Android app is not affected.

## [0.4.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.4.0) (2026-12-22)

- **Jester works inside your browser.** Connect Chrome or Edge once (tray → **Tools… → Browser**) and Jester uses
  the page itself: it clicks, types and scrolls without moving your mouse, reads whole pages, opens addresses and
  switches tabs. It talks only to Jester on your computer, only while a task runs, and never reads or fills
  passwords, card numbers or codes. [How to set it up](docs/TOOLS.md).
- **Skills.** When a task went well, say "save this as a skill called weekly report". Next time just say "weekly
  report". On the desktop and on Android, in English, Hinglish and Hindi. Sending, buying and deleting still ask.
- **Files.** Choose folders Jester may use (tray → **Tools… → Folders**): it finds, reads, writes and sorts files
  there and nowhere else. Replacing or deleting asks first, and removed files are kept for 30 days.
- **Connections.** Add MCP servers to connect other apps (tray → **Tools… → Connections**). Every use asks you first.
- **Android catches up:** the daily spending cap ($1.00 by default), "resume" after a crash, and a check that "done" is really on the
  screen.

Not tried by hand yet: the extension in Chrome or Edge on Windows and macOS (it is tested in Chromium on Linux), and
these tools with a live model.

## [0.3.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.3.0) (2026-12-21)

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

## [0.2.1](https://github.com/Projectmonetspace/Jester/releases/tag/v0.2.1) (2026-12-21)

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

## [0.2.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.2.0) (2026-12-20)

- **Hands-free:** start Jester and talk, with no key to hold. Speaking while it works holds its next click; "stop" and "ruko" stop it.
- **A new default profile, instant:** a small decision model picks most clicks, and the chat model does the rest.
- **More while it works:** new tasks wait their turn, and corrections steer the current task.
- **It writes on your screen:** answers appear under the pill, and it can circle, point at or underline things.
- **You share the mouse:** Jester waits until you let go, then puts your pointer back.
- Voice works in the downloads with the key you pasted, and there is a [setup guide](docs/SETUP.md) for every system.

## [0.1.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.1.0) (2026-12-20)

The first release, for Windows, macOS, Linux and Android.

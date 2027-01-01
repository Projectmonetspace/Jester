# Schedules, reminders and background tasks in Jester

Jester can run a task later ("every morning at 9 check my email"), remind you of something, or work in a hidden browser tab while you
keep the mouse. All of it is optional and runs on your own devices: there is no Jester server.

## Schedules and reminders

Say or type when, then what. The desktop app and the Android app understand the same phrases.

| Say | Jester |
|---|---|
| "every morning at 9 check my email and tell me what's urgent" | runs that task every day at 9:00 |
| "every weekday at 6 pm …", "every monday and thursday at 10 …", "every 2 hours …" | repeats it (a task every 5 minutes at most) |
| "tomorrow at 9 …", "in 20 minutes …", "on friday at 5 pm …" | runs it once |
| "remind me at 6 pm to call Mum", "remind me every monday to water the plants" | a reminder, no task |
| "roz subah 9 baje mera email check karo" | the same in Hinglish and Hindi |
| "when a new file appears in Downloads, sort it" | (desktop) runs when a file arrives in a folder you allowed |
| "when you start, open my notes" | (desktop) runs when Jester starts |
| "every morning at 8 brief me", "brief me" | (desktop) your appointments, reminders and tasks of the day, [without an AI model](PHASE-7.md#the-briefing-by-itself-and-what-the-phone-notices) |
| "when I get home, …", "remind me to … when I leave work" | (phone) once you have saved that place in Settings → Behaviour |
| "whenever I get a notification from Swiggy that says delivered, …" | (phone) with notification access |
| "what's scheduled?", "cancel the email schedule", "pause my schedules", "resume my schedules" | manages them |

Jester answers with the time as it understood it. Check that line, and say "cancel that schedule" if it is wrong.
A time inside a task ("book a table for 7 pm") stays part of the task.

You'll also find them in **tray icon → Tools… → Schedule**, in Android's *Settings → Schedules*, and in the terminal:
`jester schedule list`, `jester schedule add "every day at 9 check my email"`, `remove`, `pause`, `resume`, `run`.

### What happens when it's time

- **A task needs your screen**, so it doesn't just take it. Jester waits until it is free, then counts down ten
  seconds on the pill: **Skip** (or Esc twice, or "stop") drops this run, **Start now** doesn't wait. Change the time
  with `countdown_s` under `[schedules]`.
- **The screen is locked:** the computer waits until you unlock it. The phone shows a notification and starts when
  you tap it. Jester never unlocks anything.
- **Approvals still need you.** Sending, buying, deleting and the like wait up to ten minutes for your click, with a
  notification. No answer means no. With your [phone connected](DEVICES.md), you can answer there too.
- **It failed:** Jester tries again after 5 and after 15 minutes, unless you had already approved something in that
  run. After five failed runs in a row it turns the schedule off and tells you.
- **Jester was closed or the device was off:** a task up to 6 hours late is caught up once; an older one is only
  reported. Reminders are always shown, with how late they are. A run that was cut off by a crash is reported, not repeated, so nothing is sent twice.
- Each run counts towards your spending limits like any other task.
- Passwords, PINs, codes and card numbers are never kept in a schedule.

### So that it works every day

**Desktop:** Jester has to be open. **Tools… → Schedule → Start Jester when I sign in**, or `jester autostart on`. A
computer that is asleep or off runs nothing. `[schedules] enabled = false` turns schedules off.

**Android:** Jester sets the phone's own alarm, which survives a restart. Allow notifications. Xiaomi, vivo, Oppo and
some others close apps they think are idle, and *Force stop* cancels alarms: in *App info*, allow **Autostart** and set
*Battery* to **No restrictions**.

## Background tasks (desktop)

"**In the background**, find the three cheapest flights to Goa on Friday." You keep the mouse, the keyboard and the
screen; Jester works in a browser tab of its own, with your files and connections.

- It needs the [browser extension](TOOLS.md#your-browser-chrome-edge-brave-opera). It never touches your other tabs.
- By default, one runs at a time and the rest wait in line. "What's running in the background?" and "stop the background task" work, and
  Esc twice stops it too.
- An approval appears on the pill once no other task is using it, with a notification. It waits ten minutes; no
  answer means no.
- Works in schedules: "every morning at 8, in the background, check the train to Pune".
- Browsers slow down tabs nobody looks at, so some pages (video, maps, drawing) don't work there.

### Parallel tasks

**New in Jester 0.8.0.** Parallel Tasks lets you keep using the desktop during a browser lookup.
Swarm runs two browser tasks at once on supported computers. [Read the live website benchmark](SWARM-BENCHMARK.md).

- [Museum visits](hud/jester-museums.mp4?raw=true) — Jester checks adult admission at The Met while minimizing the file manager, then looks up Friday hours at the British Museum and the National Gallery in two tabs.
- [Python packages](hud/jester-packages.mp4?raw=true) — Jester checks Python.org and then looks up the Django and Flask install commands on their official pages.

Both videos are uninterrupted, silent screen recordings of Jester running on Linux with Chromium and DeepSeek via OpenRouter.
The test enters commands in Jester’s command bar and switches tabs so you can see the pages. Jester handles the lookups and the window command.
The test machine had a two-CPU quota. For Swarm only, the test process lowered the minimum from four CPUs to two. The app keeps its normal hardware checks.

On Windows, macOS or Linux, open **Tools → Parallel tasks** or select **Parallel tasks** from the tray. The page shows what is available,
the processor and memory check, and why a button is disabled. Use **Check this PC again** after freeing memory.
Connect the browser extension to run a background search and a separate desktop task.
Start with “in the background, find three bike shops in Pune”. While that runs, say “open Firefox”.
Firefox uses the foreground. The search keeps its own tab in Chrome or Edge. This works with swarm off.
A map canvas may stop updating in a hidden tab. Ask for text listings or keep Maps in front if you need the map itself.
A task already using the desktop stays there. Only one task controls the desktop mouse and keyboard.

### Voice controls

Turn on hands-free in Act mode, or use the talk key without the wake word. Set **Read replies aloud** to Auto
for hands-free or Always for spoken replies with the talk key. Leave the command bar closed for direct commands.

1. Say “Jester, swarm”. Jester explains what the two tabs can do. No paid planning starts yet.
2. Say “Jester, first task, check the weather in Pune”.
3. Say “Jester, second task, look up trains to Mumbai”. Both jobs start together.

Each follow-up has a 90-second window. You can also give both tasks in one sentence using “in parallel with”. Say “Jester, stop swarm” to discard the draft or stop both jobs.
Say “Jester, parallel tasks” to hear how to start one background task. The paired Android app accepts
the same voice commands. Its tabs run on the connected computer.

**Swarm** runs two independent web tasks in two background tabs. It is off by default. Enable **Allow Swarm on request** in **Tools → Parallel tasks** on the computer.
The setting survives restarts and controls new pairs from voice, typed commands and paired phones.
It starts no workers by itself. Turn it off to block new pairs. Say “stop swarm” to stop an existing pair.
In Act mode, with no other
background work running, type `swarm: find bike shops in Pune | compare train times to Goa`. You can also say
“swarm, find bike shops in Pune in parallel with compare train times to Goa”. Reload the extension after updating Jester.

- Use `swarm status`, `stop task 1`, `stop task 2` or `stop swarm`. Esc twice stops all tasks.
- Both tabs share your browser profile and sign-ins. Pick independent work. Each task gets its own model calls and
  task budget. Both count toward your daily limit. Only browser tools are available in the pair.
  Approval cards appear one at a time with the task number.
- Jester checks hardware locally on request. It keeps swarm off on Pentium and Celeron processors,
  with fewer than four logical processors, below 7.5 GiB usable RAM (roughly 8 GiB installed), below 3 GiB
  currently available, or if the check fails. These are conservative defaults. Heavy pages and local models
  can still slow down a supported PC. Use one background task if that happens.

On [Android](ANDROID.md), open **Your computer → Parallel tasks**. The paired computer runs these browser
tasks and rechecks its hardware before starting a pair. Update both devices first.

### Several tasks in one request

**New in 0.12.0.** Say one request with several tasks in it:
“Find three flights to Goa, check the weather there and put both into trip.xlsx.” Jester opens two browser tabs at once, then writes
the workbook with what they found. Turn on **Allow Swarm on request** and **Do the parts of one request at the same time** in
**Tools → Parallel tasks**. Both are off by default.

- One short model call decides whether the request can be split. If it can't, or no answer comes within 8 seconds, Jester does it as
  one task, the way it always did. Short requests stay one task. So does what wouldn't be clearly faster, unless you say "at the same time" (21 languages have words for it).
- Each part works in a browser tab of its own, in your files, in one open Windows program (if **Parallel Windows programs** is on)
  or on your screen. The screen is used by one part at a time, and your own tasks go first.
- A part that needs another one waits for it and is given its results. If the first fails, the ones that need it are not started, and
  the report says so.
- Two parts never share a program, a file they change or the screen. A file that you have open in Office is left alone.
- The parts have one spending limit together. Each still asks you before anything risky.
- `swarm status`, `pause task 2`, `stop task 2` and `task results` work here too. Esc twice stops everything.

It needs the same hardware as Swarm. Tested with scripted models and real files on Linux. Open Windows programs are tested with stand-ins
only, and no paid model has planned real requests yet, so how often it splits well is not known.

### Orchestrator

For one goal that needs several sources, enable **Allow automatic Orchestrator research** under **Tools → Parallel tasks**.
Try “Jester, compare admission prices at the Louvre and the Prado.”
The coordinator plans and combines findings. Browser workers can read and scroll, with no desktop input.
The whole group shares one task budget. [Setup, limits and timing measurements](ORCHESTRATOR.md).

### Local minimize on macOS and Linux

In Act mode, say “minimize Finder, Chrome and Safari” on macOS or “minimize Files and Firefox” on X11.
Jester checks the state of each existing window. It won't open an app to minimize it. Bring a window to the
front first if several windows belong to the same app. For a blocked app or an unavailable window, Jester
stops the list at that step. You can review the steps in **Task logs** from the tray or menu bar.

On macOS, allow Jester under **System Settings → Privacy & Security → Accessibility**. On Linux,
the shortcut needs an X11 window manager. A Wayland session reports the restriction and stops.
Voice transcription may still use your configured speech provider.

### Local window commands on Windows

In Act mode, try “minimize File Explorer”, “maximize this window”, “restore Notepad” or “switch to Firefox”.
Jester checks the window state through Windows without taking a screenshot or calling the planner. With online transcription configured,
hands-free can recognize “Jester, minimize Chrome” and “Jester, minimize File Explorer” in the local wake check.
Uncertain matches still use your speech engine. See [voice timing and early opening](VOICE-LATENCY.md). If several windows match, bring the one you mean to the front and repeat.
An unknown or blocked window can fail locally. With blocked apps configured, the shortcut declines browser windows
because it cannot verify the site. Longer requests can still use the planner.

You can give a list such as “Minimize File Explorer, minimize Chrome, minimize ChatGPT”. Jester checks
each existing window in order and skips ones that are already minimized. If a target is missing, blocked
or ambiguous, the list stops there. It never launches an app to satisfy a recognized minimize list.

To check what Jester heard, right-click the tray icon and choose **Task logs**. Select a timestamp
to see the saved task, recorded steps and model usage. The summary is read locally when you open it.
On Windows the default folder is `%APPDATA%\jester\logs`. Task logs can be encrypted. In PowerShell,
run `.\jester-cli.exe log` in the portable folder to list recent tasks and `.\jester-cli.exe log last`
to read the last one. Check for private information before sharing any excerpt.

### In a Windows program

"In the background, in Notepad, write milk and eggs." Jester works in that program's window, also when it is behind others or
minimised, and your mouse, keyboard and the window in front stay yours. It uses the interface that screen readers use (UI
Automation): buttons, menus, check boxes, lists and text fields. The program must be open already.

What doesn't work this way, and is then said: anything only a mouse or keyboard can do (drawing, games, drag and drop, shortcuts,
right clicks), programs that run as administrator, and text areas without a text interface, such as the page of a Word document.
Some programs put themselves in front when a button opens something; Jester then gives the front back to your window. Approvals
are asked as always. On macOS and Linux this isn't there yet; Linux has a hidden screen (below).

## Workers: another screen

A worker is a second screen for Jester. Start the task with its name: "**on virtual**, open the text editor and …".

**A hidden screen on this computer (Linux).** With Xvfb installed (`sudo apt install xvfb openbox`), the worker called
`virtual` is there already. It has its own window manager and its own browser profile (not signed in to anything), and
is gone when the task ends.

**Another computer.** Name the command that starts Jester there, in `config.toml`:

```toml
[workers.box]
command = "ssh me@box jester worker --virtual"
```

Then "on box, …". The other computer needs Jester (from source) and SSH with a key. `jester worker --check box` tries it
and saves a picture of what it shows.

- Only looking, clicking and typing happen there. The models, your keys, approvals, limits and the log stay on your
  computer, and no port is opened.
- Without `--virtual` it uses that computer's real screen. Moving its mouse makes Jester wait, and Esc twice there
  stops the task.
- Over SSH, Windows and macOS don't let a program see the desktop, so another computer has to run Linux.

## What has been tried

- **Schedules:** the shared phrase tests, the desktop app on Linux with real timers, and the Android app on a simulated
  phone. Not yet by hand on Windows, macOS or a real phone.
- **Background tabs:** a real Chromium on Linux.
- **Workers:** the hidden screen on Linux, with a real browser. The SSH command has not been tried on a second computer.
- None of this has run with a live AI model yet.

## Related

- [Jester tools: browser, folders, connections, skills](TOOLS.md)
- [Connect your phone](DEVICES.md)
- [Using Jester on a computer](USING.md)

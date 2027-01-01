# Personal features and data boundaries

In Settings → Behaviour, enable **Context reminders** to try “Remind me when I mention groceries to bring a bag”. When a submitted task includes the whole phrase, a generic notice appears. Ask “show my reminder” to display and consume the next ready reminder in the pill. The note is never executed, spoken as a reply or attached to a planner request by this feature. The original task that mentioned the topic still runs normally. Speech recognition can use a remote provider and anyone able to use the unlocked app can request display. Avoid sensitive details. No speaker or lock-screen identity check is implied.

Turn the setting off to stop matching and reading. “Forget reminder about groceries” still works when off. Up to 30 entries are kept for seven days from creation, filtered and pruned on next access. Expired data may remain on disk until accessed. Storage follows Jester's vault settings and can be plaintext if encryption is off or unavailable. The command bar omits reminder commands from its history. No syncing with paired devices. Close the running app before using CLI maintenance to avoid competing writes.

- `jester memory export-reminders new-file.json` creates an explicit plaintext copy, refusing to replace existing files. Protect and delete exports separately.
- `jester memory clear-reminders` asks before clearing local entries. Disabling the feature alone preserves entries until expiry or deletion.

## Test record

902e6c7. Linux Python 3.12, same host as Phase 1. [Raw samples](data/phase7-reminders.csv) from `python bench/reminders.py --out trial.csv`, 21 batches of 100 negative checks per condition, alternating order, batch zero warmup. Timings cover the guard and optional match, including reads from disposable local storage. No mic, keychain, encryption, model, positive writes or network. The full suite ran concurrently. No inference about battery, cold load or physical devices.

| Mode | Median µs per check | p95 of batch means µs |
|---|---:|---:|
| Off, no reads | 0.363 | 1.144 |
| On, missing file | 6.867 | 8.810 |
| On, 30 topics | 92.156 | 122.062 |

Focused tests cover no matching when disabled, whole words, duplicate topics, one consumption under simultaneous reads, expiry, sensitive words, explicit deletion, export collisions, corrupt data, command history and a simulated foreground task. To roll back, export or clear first, turn the option off, then revert 902e6c7. Old versions ignore the new data file.

## Evaluation of further sources

| Candidate | Decision for this build | Evidence needed before expansion |
|---|---|---|
| Speaker identification | Built since, as a preference: [Prefer my voice](#prefer-my-voice). A voice match still cannot authorize actions | Real microphones, a second day, replay trials |
| Camera | No sensor permission or capture | Per-use consent, camera indicator, lock and cancellation tests |
| Android offline inference | Keep existing paired path separate | Measured memory, thermal, language and battery limits on Android |
| Calendar and notifications | No background reading. Use existing explicit schedules | Per-source grants, redaction and revocation during work |
| Shared history | Keep reminders device-local, independent of existing shared facts | Per-device consent, deletion propagation and conflict tests |
| Workflow learning | Keep user-authored skills. No passive recording | Preview, edit, approve, expire and remove learned steps before execution |

These are design assessments. No additional sensors, calendar integration, background monitors or biometrics shipped in this branch.

## Reviewable workflow suggestions on the 1.0 branch

d100226 adds **Tools → Skills → Suggest repeated workflows until Jester exits**. Default off. This covers successful local foreground Act tasks. After the same task with the same supported guide steps twice, Jester offers a generic reminder. Choose **Review suggestion**, inspect the exact request, edit the steps, remove private information and give it a distinctive name. Cancel keeps the draft. Discard removes it. Turning the option off clears suggestion state. Nothing starts automatically. Saved skills continue using the normal skill matching rules and approval checks. Select the skill and use Delete to remove it.

The suggestion tracker stores up to 12 session-only fingerprints and one draft in RAM. It never records input events. It accepts 2–25 successful app launch, named click, scroll or hotkey steps. It skips typed content, tool calls, explicit approval steps, detected secrets, external requests, scheduled jobs, task continuations and already matched skills. It can miss real repeats, and labels or requests can still include personal information. Existing logging and manual last-task skill capture are separate. Approved skills persist locally under Jester's vault settings and can be included in planner requests. No cross-device learning or new background service.

129 focused checks passed including a real agent loop with a simulated screen and scripted provider, no extra calls, editable Qt review, refusal to overwrite a name, revocation, save and delete. [Raw local benchmark](data/workflow-review.csv) from python bench/suggestions.py --out new.csv on Linux with Android tests running. One warmup and 20 alternating batches per mode, 100 synthetic completions per batch. Disabled branch median 0.017 µs per completion, enabled 885 µs (p95 1,430 µs, median process CPU 564 µs). Each enabled batch found 50 repeats. This isolates matching after a task, excluding UI, storage and execution. No idle timer or inference call.

## Local calendar and morning briefing

cd7857f. Open **Tools → Schedule → Morning briefing**, select a date and choose a UTF-8 .ics export (2 MiB and 2,000 entries maximum). The file picker grants one read. The briefing lists scheduled events with local times and titles. The **Meeting notes** tab prepares editable agenda, decision and follow-up sections for each. Copy edits before clearing. The app does not save notes or sync them. The source file, clipboard and any external copies are separate. As with any visible text, avoid running screen-reading tasks over private content.

No background account access, model prompt, speech, calendar modifications, imported alarms, or opening links. Only selected event fields are decoded. Calendar titles can still contain personal information. Times with no zone are treated as local. The view supports one-off meetings, all-day events and a subset of daily and weekly rules including exclusions. It flags skipped events. Repeated identifiers, overrides, unsupported time zones and complex recurrences can cause omissions. Review the original before relying on the agenda. Message summaries remain open. The next section has the briefing that comes by itself.

[Raw synthetic timings](data/briefing.csv) from python bench/briefing.py --out new.csv on Linux. With 100 entries the first read and draft took 139.84 ms including parser import, then 14.37 ms median over five repeats. With 1,000 entries the warm median was 136.01 ms. All 12 trials found exactly the expected events. No GUI or provider in these timings. The calendar parser loads on first read. 28 desktop checks passed with time zones, exclusions, cancellation, filtering, close during read and clearing edits. The first source selftest caught a missing import in the new probe, corrected before this run. Both frozen Linux selftests passed at cd7857f, including the time-zone recurrence and external-agent relay. Same development dependencies as in [Phase 6](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#linux-packaged-relay-check).

## The briefing by itself, and what the phone notices

**On the computer.** Tools → Schedule → Morning briefing has a second part, “By itself, every day”: a time, every day or weekdays, and a calendar if you want one. You can also say “every morning at 8 brief me”, and “brief me” at any time. At that time Jester lists today's appointments, reminders and scheduled tasks on the pill. No AI model reads them. The notification and the spoken line give only numbers and the first time (“Today: 2 appointments, the first at 09:30, 1 reminder”), so a locked screen or a room hears no titles. A paired phone gets the same line.

- The calendar is a file on this computer, or the private https link that a calendar service gives you. In Google Calendar that is Settings → your calendar → “Secret address in iCal format”. Whoever has that link can read the calendar, so Jester keeps it encrypted with your schedules, shows it nowhere and leaves it out of logs and error messages. It asks only https addresses, also after a redirect, and reads 12 MiB and 20,000 entries at most.
- **Turn off** removes the schedule and the calendar with it. Pausing schedules pauses the briefing too.
- It works while Jester is open. A briefing that is more than six hours late is left out.
- A calendar that can't be read is said on the pill. Repeats beyond simple daily and weekly ones are left out and counted.

**On the phone.** “When I get home, …”, “remind me to buy milk when I leave work” and “when I get a notification from Swiggy that says delivered, …” are now schedules, in English and Hindi. “When” means the next time, “whenever” and “every time” mean each time, and the reply says which. The rules are in `spec/schedule.json`, and both cores pass the same 18 new examples. On a computer the reply is that only the phone can notice that.

| | Places | Notifications |
|---|---|---|
| Android permission | Precise location, asked for when you save a place. “All the time” is asked for separately | Notification access, given in Android's settings |
| Without it | The schedule is kept and the reply says what is missing | The same |
| What Jester keeps | The points you save, at most 20, encrypted on the phone. Not where you are or were | Nothing. It compares the app, and your words if you gave some |
| Who watches | Android, within 150 m of the point. Jester asks for nothing while no schedule waits for a place | Android passes on new notifications. Jester lets go of the access when no schedule waits for one |
| To end it | Delete the place or the schedule, or take the permission away | Delete the schedule, or take the access away |

A task that starts this way follows the same rules as one that starts by the clock: a countdown with Skip when the phone is unlocked, a notification that waits for your tap when it is locked, and an approval before it sends, buys or deletes. What a notification says never reaches a model, so it can't give Jester orders. The task is the one you wrote.

Checked on Linux: the parsing in both cores, the window, a briefing at its time and on request, redirects and errors that don't name the link, and on a simulated Android phone the permissions, arriving, leaving, matching and deleting. A CI job repeats a real notification of another app and a pretend GPS on an Android emulator. After 0.12.0 the briefing also read two public calendars from Google's own address (0.4 s each) and said it when one didn't exist. Not checked: the private link of a real account, a real phone in a pocket, how late Android notices a place there, and battery use.

## Ask about a photo on Android

Open **Home → Ask about a photo** with an image-capable primary planner and image sharing enabled. Choose **Open camera once** and return a small preview from the camera app. Review the destination, photo and editable question. Only **Send photo and question** sends the JPEG and text. **Discard photo**, **Stop and clear**, leaving the page or backgrounding the activity clears the current review. A provider may already have received the data when you stop. The camera app may retain its own copy.

The page requests no additional Android permission. It uses the system camera intent and protects the screen with FLAG_SECURE. There is no background camera or new chat entry. A request uses the current primary planner alone, the existing spending checks and ledger, and a 320-token output limit. The answer is plain text with no tool execution. Check the displayed provider before each send. A local server may forward data elsewhere. Do not send sensitive images.

Four Robolectric checks passed using a generated bitmap and scripted providers. Covered simulated camera return and discard, disabled capture, cancellation before send, destination change, JPEG resizing, one destination on provider failure and a zero-dollar cap with a paid model. No camera hardware, paid calls, real photographs, or recognition quality were tested. Interaction tests run in separate JVMs because this Compose fixture cannot reliably redraw in a second test on a new main thread.

[Raw Android app test durations](data/android-photo-suite.csv) from the Gradle debug unit suite, 64 passed in 14 test classes with Robolectric, including paired tests with the Python peer. 7 min 13 s elapsed with offline dependencies. Times include fixture and JVM setup and are not phone latency.

## History on your devices

Computer: Tools → **History**. Phone: Home → **History**. Off until you choose how long to keep it: 1, 7, 30 or 90 days, or a year.

| | |
|---|---|
| What is kept | What you asked, the answer, the time, the device and whether it finished. At most 500 entries of 2,000 characters each |
| What is left out | Screens, sound, files and steps. Also anything that looks like a password, a code or a card number |
| Where | `history.json` in Jester's data folder, encrypted with a key in your keychain. Without a keychain nothing is kept, unless you press **Keep it readable** on the History page. The page says which it is. No model reads it |
| Sharing | *Share it with* the other device, off until you turn it on at both ends. Until both have said yes, nothing but deletions is sent. Both devices need the version after 0.12.2 for it. It uses the existing encrypted link between paired devices, no server |
| Expiry | An entry that is too old is never shown, saved or shared, also while the page stays open |
| Deleting | One entry or all of it. A paired device deletes it too, as soon as it is connected, even when sharing is off |
| Export | A plain text file where you want it. That file isn't encrypted, and deleting the history doesn't change it |

To make a deletion work on a device that was away, Jester keeps the random number of the deleted entry (not its words) for up to 400 days.
Tasks started by another program or from the phone aren't kept a second time on the computer.

**Check.** Ten cases in [`history.json`](../spec/fixtures/history.json) (two devices that share, delete and miss each other) pass in both cores, with
[`test_history.py`](../core/tests/test_history.py), [`test_history_page.py`](../desktop/tests/test_history_page.py), `HistoryTest.kt`, `HistoryScreenTest.kt` and
`TogetherTest.kt`, which runs the phone against the Python side of the link. **Not tried:** two real devices.

**Limits.** Leaving out secrets works by pattern and can miss one. A device that is never connected again keeps its copy. Backups you made of the folder aren't touched.

## A model on the phone itself

Android: Settings → Models → **On this phone**. Nothing is downloaded or used until you choose it.

| | Gemma 4 E2B | Qwen3.5 0.8B |
|---|---|---|
| What it does | Answers questions and takes simple steps on the phone | Only answers questions, and is often wrong about facts |
| Download, with Google's engine | 2.5 GB | 0.5 GB |
| Storage in use | about 3.3 GB | 0.5 GB |
| Phone | about 6 GB of memory | about 3 GB |
| Made by, licence | Google, Apache-2.0 | Alibaba, Apache-2.0 |

*When to use it*: **Without internet** (set after the first download), **Always**, or **Never**. Which model does a task is settled when the task begins. With
the model on the phone nothing of that task goes to another one, also when it can't do it; with a model online the phone's is never used instead.
Asking about a photo and speech recognition have settings of their own and may still use the internet.

**How it works.** The usual instructions are far too long for a model this small. It gets short questions instead: is this a question or something to do, what is the one next
step, is it finished. The rules for what needs your yes are the same as for every model and don't rely on what it says about risk. It doesn't see pictures. A long
screen is cut to its first part.

**Downloads.** Fixed versions, sizes and SHA-256 in [spec/phone_models.json](../spec/phone_models.json), https only. A download that stops goes on from there. The engine
([LiteRT-LM](https://developers.google.com/edge/litert-lm/android) 0.21.0) isn't in the app; it is checked each time before it is loaded.

**Heat, battery and memory.** It doesn't start while Android calls the phone severely hot, at 10 % battery or less without a charger, or with too little free memory, and
says which. This is checked again before each of its answers. The memory is given back after two minutes without a question, or when Android asks for it.

**Deleting.** *Delete* at the model, or all of them in Settings → Privacy → Remove. The engine goes with the last model.

**Check.** `PhoneModelTest.kt` (downloads, stop, changed files, steps, approvals, Show Me) and `PhoneModelScreenTest.kt` use a pretend model. The real Gemma ran through the same Kotlin code
on Linux: it answered a question, turned on a switch on a simulated screen, saw that it was done, and stopped when told. By hand on Linux with 4 processor cores: a step took
1.5 to 2.5 s and 1.65 GB of memory at most; of 18 requests, two in Hindi, Gemma told 17 apart as question or task and Qwen 16. Gemma answered 5 of 5 questions, one in Hindi. A small set, not a benchmark.
`android-emulator.yml` downloads both models on an Android emulator with the release build, switches the internet off, asks them and deletes them.

**Not tried:** a real phone. So speed, heat and battery use there are unknown.

**Limits.** Expect mistakes. In the trials Gemma sometimes repeated a step it had done (Jester now stops it from doing so twice in a row), typed a question into a search field, and tapped *Sign in* where it
should have asked. Tasks with many steps are for the models online. While it works, a new order is matched by fixed rules, not by a model.

## Shared conversation

[How to try it](TRY-1.0.md#review-an-exchange-with-a-paired-device). Both peers must open a live view. Each can send up to five entries of 4,000 UTF-8 bytes each within 15 minutes. Only an explicit send transmits text. Loading the last eligible local exchange makes an editable draft with best-effort secret redaction. Always inspect it. You can select and copy individual passages for follow-up. No automatic history sync, tool calls or background replay. New screen tasks are blocked during review.

The review uses the existing paired TLS link. Each view has its own random address and accepts ordered entries from its selected peer. Each side clears the view on close, detected disconnect or expiry. A close reaches the other device only if the message is delivered. Copies, original task data, clipboard history, keyboards and screenshots outside Jester are separate. The app creates no new persistent transcript. Android requests secure display. Desktop capture protection depends on the operating system.

[Raw timings](data/paired-conversation.csv) from `python bench/paired_conversation.py` on the Linux build host during Android compilation. Six fresh views, five exchanges per view, one established loopback TLS connection, generated text, simulated phone and no model calls or cost. Sending and receiving 64 bytes each way took 1.154 ms median and 2.801 ms maximum across 15 runs. At 4,000 bytes each way the median was 2.606 ms and the maximum was 5.321 ms across 15 runs. Timing starts at the local send and ends when the reply is in memory. Pairing, UI refresh (up to 500 ms on desktop), a physical device and Wi-Fi latency are excluded.

## Prefer my voice

Settings → Voice → **Prefer my voice**, on a computer with hands-free. Off until you turn it on.

1. *Get the files* fetches a small model once (14 MB, `vosk-model-spk-0.4`, Apache-2.0, fixed version and SHA-256 in [spec/wake.json](../spec/wake.json)).
2. *Teach it my voice* shows five sentences to read aloud. One that is too short, or that sounds like another person, is asked again.
3. From then on a hands-free sentence that is clearly someone else's is left out before anything is sent. The pill says so.

*Delete my voice* turns it off and removes the numbers and the model. *Turn it off* keeps them.

**What is kept.** `my-voice.json` in the data folder: 128 numbers, the date and how many sentences they come from. It is encrypted when Jester's
other files are. The sound is never written or sent. It isn't copied to the phone.

**What it is not.** A lock. It approves nothing: questions still need a click. “Stop” isn't checked, so anyone can stop Jester. A sentence
with less than a second of speech is taken as yours, and so is one spoken over Jester's own voice. Holding the talk key isn't checked. If the
files are missing or broken, Jester says so and listens to everybody. While it is on, apps don't open before the end of the sentence.

**Check.** [`test_my_voice.py`](../core/tests/test_my_voice.py), [`test_my_voice_page.py`](../desktop/tests/test_my_voice_page.py). With the real model and
the real window, on recordings of people reading ([LibriSpeech dev-clean-2](https://www.openslr.org/31/), 26 people), the first version kept 66 of 66 sentences of
the owner and left out 206 of 300 of the others' (69%). A check took 150 to 170 ms on this container and about 100 MB of memory while hands-free listens; nothing of
either when it is off.

**Tuned after 0.12.0.** One fixed limit is too low for a voice that resembles many others. Jester now also asks how much closer the sentence is to you than to a crowd of
80 others. The crowd is synthetic ([voice_crowd.json](../spec/voice_crowd.json), 14 KB), so no real person's voice is in the program, and what you taught it stays valid.
Everybody in the recordings was the owner once ([raw](data/tune-my-voice.csv), `python bench/my_voice.py`):

| Length of the sentence | Yours kept, before → now | Others left out, before → now |
|---|---:|---:|
| 3 s | 221 → 221 of 221 | 69.1% → 86.7% |
| 1.6 s | 147 → 150 of 151 | 82.2% → 83.6% |

So about one longer sentence in seven from another person still gets through, and one short one in six. The limits were chosen on these same people, so expect a little less with
others. The comparison itself adds 1.5 ms.

**Not tried.** A real microphone in a room, the same person on another day or with a cold, children, languages other than English, a recording of the owner
played back (expect it to pass), and Windows or a Mac by hand. The phone has no such setting.

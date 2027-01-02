# What happens to your voice

This page is about sound. For keys, screenshots and logs, see *Safety* in the [README](../README.md).

Hands-free is off until you turn it on. With it on, there are these ways to listen:

| | Who hears "Jester" and "stop" | Who turns the rest into text |
|---|---|---|
| **Computer** (Windows, Linux, Mac) | your computer | your speech model (OpenRouter, Gemini or Groq), or your own computer with [local speech-to-text](SETUP.md#install-with-python) |
| **Phone: its own recogniser** | the phone, or Google over the internet if your language isn't on the phone | the same recogniser |
| **Phone: Jester's own detector** (optional download) | the phone | your speech model |
| **Phone: your key for every sentence** | your speech model, only after you said yes to "Everything you say near the phone will be sent to …" | the same speech model |

A phone without a recogniser never picks the last one by itself: hands-free stays off and says why.

## The five cases

For the computer and for the phone with Jester's own detector. A test counts the web requests in each case:
[test_audio_requests.py](../desktop/tests/test_audio_requests.py) for the computer,
[WakeTest.kt](../android/agent/src/test/kotlin/dev/jester/agent/WakeTest.kt) and
[VoicePrivacyTest.kt](../android/app/src/test/kotlin/dev/jester/app/VoicePrivacyTest.kt) for the phone.

| When | What happens to the sound | Requests |
|---|---|---|
| **Before the wake word** | It stays in memory on your device while the detector listens, and is then dropped. | 0 |
| **While you say "Jester, …"** | The detector also looks at the first one or two seconds. If it hears the name, "Listening…" shows and the connection to your speech model is made ready, so it answers sooner. No sound goes with that: the detector's answer about the whole sentence decides. | 0 with sound |
| **While you go on: "… open Chrome and …"** | With early commands on, a second recogniser on your computer writes down the start of the sentence to see whether it opens an app. With **Show your words while you speak** on, it goes on for at most 30 seconds and the pill shows what it wrote. It listens after the name, or while you hold the talk key. What it wrote is neither saved nor sent. Your speech model gets the sentence when you have finished it, as before. | 0 |
| **An everyday order after the name**: “Jester, new tab”, “… volume up”, “… next song” | In Act mode with an online speech model, while no task runs, a small recogniser on your computer checks whether the sentence is exactly one of [twelve harmless orders](USING.md#quick-commands-that-need-no-ai-model). If it is sure, the sentence isn't sent. If not, the usual rules follow. | 0 when it is sure |
| **A named minimize shortcut on Windows** | In Act mode with online hands-free transcription, the final wake check can recognize a complete, high-confidence command such as “Jester, minimize Chrome” locally while idle. Ambiguous speech follows the usual rules. | 0 with sound for a local match |
| **After a false wake** (something sounded like "Jester") | That one sentence is sent, from the name on. The text shows it wasn't for Jester: it is ignored, and what follows stays on your device again. | 1 for that sentence, 0 after it |
| **During the follow-up time** (20 s after you speak to Jester, 30 s after a task, or while it asks you something) | Each sentence is sent without the wake word. The pill, the tray and the notification say who gets it. A "stop" is heard on the device and not sent. | 1 for each sentence; 0 once the time is over |
| **With "Prefer my voice" on** ([how](PHASE-7.md#prefer-my-voice)) | A sentence for Jester is first compared with your voice on this computer. One that is clearly someone else's is dropped. "Stop" isn't compared. | 0 for one that is dropped |
| **While a task runs** | "Stop" is heard on the device. Other talk stays there too, unless you say "Jester, …" or the follow-up time is still open. | 0, or 1 for each "Jester, …" |
| **When the detector crashes** | The sentence it crashed on is dropped, not sent. The detector starts again once. If it crashes again, hands-free turns off and says so. | 0 |

"1" is one try at your speech model. If that model hears nothing, Jester asks the second one you chose, which makes 2.
Sound is never written to disk. *Test my voice* uses only the detector: nothing is sent or saved.

**While Jester speaks**, the same rules hold: the detector on your device listens for the name, and unless the follow-up time is open, only a sentence with the name is sent.
Jester's own voice may be in the recording; its words are taken out of the text afterwards.

On the phone, early commands use the unfinished texts that the phone's own recogniser gives anyway. Nothing more is recorded or sent
for them. With Jester's own detector or an online model on the phone there are no early commands.

With the phone's own recogniser, Android decides what is sent; Jester can't see or count that. Choose Jester's own detector
if nothing may leave before "Jester".

## How well the detector hears "Jester"

Measured with the detector as it ships. The calls are the word "Jester" cut out of sentences that
people read aloud (LibriVox and Common Voice), because no public recordings of people calling Jester exist. None of those readers
is known to have an Indian accent, so that is not measured: *Test my voice* shows how well it hears you.

| | First detector | Now |
|---|---|---|
| "Jester, …" at the start of a sentence, real voices (192 calls, 90 people) | 174 heard (91%) | 183 (95%) |
| "Jester" alone, real voices (221, 100 people) | 200 (90%) | 210 (95%) |
| "…, Jester" at the end, real voices (198, 90 people) | 169 (85%) | 171 (86%) |
| "Jester, …" / "Hey Jester, …", computer voices (128 each) | 90 / 126 | 123 / 127 |
| Woken by other talk: 6,083 sentences by 2,917 people, 9.3 hours, 3.6 of them with South Asian accents | 16 times, 1.7 an hour | 18 times, 1.9 an hour |

- "Hey Jester" is a little safer than "Jester" if it misses you often. Both work everywhere.
- Talk about a jester can wake it, mostly when the sentence starts or ends with the word. "The court jester was funny" did so in 2 of
  32 computer-made recordings. That one sentence is then sent.
- "Jester, stop" is a stop, also when it sounds like "yes to stop": 405 of 442 heard (92%; the first detector heard 337), made by joining a real
  "Jester" and a real "stop" of two people.

## The detector's files

Every file has a fixed version and a known SHA-256, written in [spec/wake.json](../spec/wake.json). Downloads use https only, also
after a redirect. A file is checked before it is used, and again each time it is loaded. One that is incomplete or changed
is deleted and never loaded.

| | In the installer | Downloaded, when you ask for it |
|---|---|---|
| Windows, Linux and Mac downloads | the engine (Vosk) and the English model | the Hindi model for "Do you also speak Hindi?": 44 MB |
| Python ([with `--extra handsfree`](SETUP.md#install-with-python)) | – (pip fetches the engine) | the English model: 41 MB; Hindi: 44 MB |
| Early commands on a computer (*Voice* page, *Get the files*) | – | a fuller English model: 41 MB |
| "Prefer my voice" on a computer | – | a model that tells voices apart: 14 MB |
| Android | nothing | the engine and the English model: 55 MB; Hindi: 44 MB |
| Android, [a model on the phone](PHASE-7.md#a-model-on-the-phone-itself) (its files are in [spec/phone_models.json](../spec/phone_models.json)) | nothing | the engine and the model you choose: 0.5 or 2.5 GB |

## A model on the phone

With a model on the phone (Settings → Models → On this phone), what you ask and what is on the screen aren't sent to any model online. Your *voice* still
goes where the voice settings say, a photo you ask about goes to the model shown there, and a task that opens a website or an app uses the internet as that app does.
[How it works, and the limits](PHASE-7.md#a-model-on-the-phone-itself).

## Your history

Off until you choose how long to keep it. Then Jester keeps what you asked and what it answered, encrypted on that device. On a computer without a
keychain it keeps nothing, unless you allow a file that others could read with **Keep it readable** on the History page. What is too old is never shown, kept or shared. It goes
nowhere unless you turn on sharing with a paired device, on both. Deleting works on both. [What is kept, and the limits](PHASE-7.md#history-on-your-devices).

## Reports about a problem

Jester sends no reports. **Report a problem** shows you the text, which has the versions of Jester and your system in it, and your click opens GitHub's form with it in your browser. You read it there again and submit it yourself. Everybody can read it then. A connected program can write such a report too, but it can't send it or press the button.

## Text in a terminal (Linux)

Jester can read the last lines of a terminal window on Linux. Before they go to a model, likely passwords and keys
become `[hidden]`: `DB_PASSWORD=…`, `--password …`, `mysql -p…`, passwords in web addresses, private key blocks and
the usual shapes of API keys. You still see the whole command on the approval card.

This is a net, not a promise. A password with nothing around it that says so is not recognised. A **screenshot** that
Jester sends to a model that can see still shows whatever is on the screen: clear the terminal first, or block the
app in the settings.

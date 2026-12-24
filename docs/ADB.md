# Control an Android phone from your computer with AI (Jester over ADB)

`jester --android "do X"` runs a task on an Android phone connected to your computer. Nothing is
installed on the phone: Jester uses only stock `adb` commands (`screencap`, `uiautomator dump`, `input`,
`monkey`, `getevent`). The model, your keys, the safety gate and the action log all stay on the computer.

Use this when you'd rather not install the Jester app, when you're testing, or when you want the
desktop's bigger models and logs. To run Jester on the phone by itself, use [the app](ANDROID.md).

## Set up

1. Install Android **platform-tools** (the `adb` command) from developer.android.com/tools/releases/platform-tools,
   or with your package manager (`brew install android-platform-tools`, `apt install adb`,
   `winget install Google.PlatformTools`). Jester looks for `adb` in this order: `JESTER_ADB`, your `PATH`,
   `ANDROID_HOME` / `ANDROID_SDK_ROOT`, then the default Android Studio SDK folder.
2. On the phone, turn on **USB debugging**: Settings > About phone > tap *Build number* 7 times, then
   Settings > System > Developer options > USB debugging.
3. Plug the phone in and tap **Allow** on the "Allow USB debugging?" prompt. `adb devices` should list it
   as `device`.

Wireless works too: pair with `adb pair` / `adb connect` (Developer options > Wireless debugging), then
pass the address with `--serial 192.168.1.20:5555`.

## Use

```bash
jester --android "open the clock and add an alarm for 7:30"
jester --android --serial R58N123ABC "turn on dark mode"   # when several devices are connected
jester --android --view "find the nearest pharmacy"        # also mirror the phone in a window (scrcpy)
jester --android "where is the share button" --point      # show me, don't tap
```

All the usual options work: `--profile`, `--model`, `--max-steps`, `--max-cost`, `--stats`.

| Do this | To |
|---|---|
| touch the phone's screen | pause; then **Enter** at the terminal carries on, **s** + Enter stops |
| press **Volume-down twice** within a second | stop at once |
| press **Ctrl+C** at the terminal | stop at once |
| type **y** + Enter at an approval prompt | allow a send, call, delete, purchase, submit or settings change |

Approvals happen at the terminal, never automatically: if you don't answer within 20 seconds, the step is
cancelled. Passwords, PINs, one-time codes and payment details are never typed: Jester stops and asks you
to enter them on the phone, then press Enter. While Jester waits on you like this, touching the phone
doesn't count as taking over.

`--view` opens a view-only [scrcpy](https://github.com/Genymobile/scrcpy) window if scrcpy is installed.
Jester never sends input through it; it's there so you can watch.

## How it works

Each step, Jester takes a screenshot (`screencap`) and reads the accessibility tree (`uiautomator dump`)
at the same time, then turns the tree into the same numbered elements the phone app uses. Actions map to
`input tap`, `input swipe` (a swipe in a direction moves 35% of the screen; long-press is a swipe that
doesn't move), `input text` and `input keyevent`. Apps open with `monkey -p <package>`; everyday names
("clock", "messages", "camera") are matched to installed packages.

Takeover detection reads the phone's touchscreen with `getevent`. Jester's own taps are injected above the
kernel and never appear there, so any touch it sees is yours.

ADB mode uses only the `adb` command, not the `adbutils` or `uiautomator2` Python packages.
uiautomator2 pushes and runs its own server on the phone, and plain adb was enough.

## Limits

- **Typing is ASCII only.** `adb shell input text` can't type accents, other scripts or emoji. Jester stops
  that step and asks you to type it yourself.
- **Speed.** Each observation costs a screenshot and a tree dump, which takes a second or two on a typical
  phone. This is slower than the app, which reads the tree in-process. So far it has been measured only on
  an emulator without hardware acceleration, which is 10–20x slower than a phone. For slow emulators, set
  `JESTER_ADB_SLOW=10` to scale every adb timeout.
- **Don't run the Jester app at the same time.** `uiautomator dump` suspends other accessibility services
  while it runs, including the app's.
- **Screens that can't be read.** Apps that block screenshots (banking, DRM video) show up black. A screen
  that is still animating may return no tree; that step then uses the screenshot alone.
- **Empty fields on older Android.** Before Android 13, `uiautomator dump` doesn't report hints, so an empty
  field shows its hint ("First name") as its text.
- **The phone must be unlocked.** Jester won't unlock it for you.
- **Touch takeover needs `getevent`.** It works without root on standard Android. If a device blocks it, the
  run says so at the start. Volume-down twice also uses `getevent`; Ctrl+C always works.

## Tested

The following were tested on an Android 11 emulator (API 30, x86_64, software rendering):

- **Reading screens:** the home screen and the contact editor.
- **Typing:** into a form field, including `clear` and a literal `%`.
- **The fast path:** `jester --android "open clock"`.
- **A touch:** it pauses the task. Enter resumes it at a terminal; with no terminal, the task resumes after 5 s.
- **Volume-down twice:** it stops the task.

None of this has been run on a real phone yet.

## Related

- [Jester for Android, the app](ANDROID.md)
- [Connect the phone and your computer](DEVICES.md)
- [Set up Jester](SETUP.md)

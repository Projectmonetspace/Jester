# Connect your Android phone and your computer with Jester

Connect the Jester app on your Android phone with Jester on your computer, and each can use the other: tasks, answers,
memory, files and notifications. It is optional. The two talk straight to each other, encrypted, on your own network.
There is no account and no Jester server.

## Connect them

You need Jester open on the computer, the Jester app on the phone, and both on the same Wi-Fi (or the same VPN, such as
Tailscale, when you are away from home).

1. **Computer:** tray icon → **Tools… → Phone → Connect a phone**. It shows a code that is good for five minutes. If
   the system's firewall asks, allow Jester on *private* networks.
2. **Phone:** open Jester → **Your computer → Connect**. Pick your computer, or type the address it shows. Type the code.

They find each other by themselves from then on. **Forget**, on either side, ends it.

## What you can do

| Say or type | Where | What happens |
|---|---|---|
| "**on my phone**, open WhatsApp and read me Sam's message" | computer | the phone does it, with its own model and limits. The pill on the computer tells how it goes |
| "**on my computer**, find last month's invoice" | phone | the computer does it once its screen is free |
| "continue this on my phone", "continue this on my computer" | the one that is working | it stops here, and the other goes on from there |
| "stop it on my phone", "stop it on my computer" | the other one | stops it there |
| "send report.pdf to my phone" | computer | Jester looks in the [folders you allowed](TOOLS.md). Or **Tools… → Phone → Send a file…**, or `jester send FILE` |
| **Share → Your computer**, in any app | phone | sends the file. It lands in *Downloads/Jester* |
| "remember that my sister is Priya", "forget my sister" | either | both know it, or neither does |

You can call either one by its name ("on Pixel 8, …"), and say it in Hinglish or Hindi: "phone par WhatsApp kholo".

- **Answers on either device.** When a task has a question or wants to send something, both devices show it. The first
  answer counts. An approval is always your own tap or click: a voice, a page or a model can't give one.
- **You're not at the computer?** Reminders, results and questions of scheduled tasks go to the phone too.
- **The phone is locked:** a task from the computer waits there as a notification, up to an hour, until you tap it.
  Jester never unlocks a phone.
- **Not connected just now:** what was sent waits and arrives when the two meet again. A task waits an hour at most.
- Files can be up to 2 GB. Files that hold keys or passwords (`.env`, private keys and the like) are not sent by a task.

## How it is protected

- **Encryption:** TLS 1.3. The phone remembers this computer's own certificate from pairing and talks to no other.
- **The code** has ten characters, works once, for five minutes and five tries. It is never sent: each side only
  proves that it knows it, and the proof is tied to this connection, so nobody in between can pass it on.
- **Nothing listens** on the computer until you connect a phone. Then Jester listens on port 47832 for that phone only.
- **What a connected device can do:** give the other one tasks, as if you had typed them there. The other's own rules
  still hold: approvals, blocked apps, spending limits, and passwords, PINs and codes that are never typed. So connect
  only your own devices, and *Forget* a phone you lost.
- Your model keys never leave the device they are on.

## Settings

The three switches in **Tools… → Phone**, or in `config.toml`:

```toml
[devices]
enabled = true              # false: no link at all
port = 47832
share_memory = true         # what you ask Jester to remember or forget holds on both
approve_from_phone = true   # a tap on the phone may approve a step of a task on this computer
notify_phone = true         # reminders and results go to the phone when you aren't here
```

The phone has *Share what I ask Jester to remember* and *I can approve this phone's steps with a click on the computer*.

## If it doesn't connect

- Both on the same Wi-Fi? Guest networks, and some routers' "client isolation", keep devices apart. A VPN such as
  Tailscale gets around it.
- **Windows:** *Settings → Network → your Wi-Fi → Private network*, and allow Jester in *Windows Security → Firewall →
  Allow an app*.
- **macOS:** allow Jester under *Privacy & Security → Local Network*.
- **Phone:** set *App info → Battery → Unrestricted*. A phone that has been lying idle may still answer some minutes late.

## What has been tried

The real phone app, on a simulated phone, connected to the real desktop code on the same machine: pairing, tasks both
ways, approvals, handing over, memory, files and reconnecting. **Not yet** a real phone over a real Wi-Fi, and not with a
live AI model.

## Related

- [Jester for Android](ANDROID.md)
- [Schedules and background tasks](BACKGROUND.md)
- [Security](../SECURITY.md)

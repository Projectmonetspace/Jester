# Security policy for Jester

Report a security problem privately, and please don't open a public issue for it. Only the newest release gets fixes.

## Report a problem

1. Open the [Security tab](https://github.com/Projectmonetspace/Jester/security) of this repository.
2. Click **Report a vulnerability**. Only the maintainers can see what you write.
3. Say which version and system you use, what happened, and how to make it happen again. Leave out real passwords, keys and messages.

If you don't see that button, open an [issue](https://github.com/Projectmonetspace/Jester/issues/new/choose) that says only that you
have a security report. Leave the details out, and we will arrange a private way to send them.

You don't need to have a fix. Something that made Jester act without asking you is worth a report, even if you can't repeat it.

## What Jester protects, and from whom

Jester can see your screen and use your mouse, your keyboard and the accounts you are signed in to. So the question is who
gets to steer it, and what it may do without you.

| Who or what | What holds it back | What it doesn't stop |
|---|---|---|
| **Text on a page, in a mail or a file** that gives Jester orders | Fixed rules, not the model, decide: what you never asked for (send, call, delete, buy) is refused, and the rest needs your click. Orders to AI assistants are recognised in 13 languages and warned about. | Harmless-looking steps on a wrong track. Orders inside a picture are seen only by the model. |
| **A model that is wrong**, or turned against you | The same rules, on every action. The screen is read again right before a step, and after your click. Blocked apps, limits on steps, money and time. "Done" is checked. | A button whose name doesn't say what it does, if the model doesn't say it either. |
| **A voice, a TV or a recording** near the microphone | Approvals are clicks only. Before "Jester" no sound leaves the computer ([your voice](docs/PRIVACY.md)). | Anybody who says "Jester, …" can start a task. |
| **A connected tool** (MCP server) | It starts only if you added it, gets none of Jester's keys, and asks before each use. One you let run freely asks again if its description or its inputs change. | It is a program that runs as you. If only its code changes, Jester can't notice. Add only what you trust. |
| **A program you let use Jester** (Codex, Claude Code, …) | Each has access only after your click, for a time, with its own permissions. It sees the screen only if you turn that on, never password managers, online banking or what you exclude. Deleting, sending, paying and passwords are asked about in every mode. No key stands in its configuration. | It thinks for itself, and what it sees goes to the company of its model. Another program that runs as you can take its place. Jester can't recognise everything that is private. |
| **Someone on your network**, or between phone and computer | See *Your phone*, below. | |
| **A copy of your disk or a backup**, another user of the computer | See *What is kept*, below. | |
| **A program that runs as you**, or an administrator | Nothing. It can read the screen, press keys and ask the keychain, with or without Jester. | |

## The hidden screen is not a wall

The worker called `virtual` (Linux) is a second screen, so that Jester doesn't get in your way. It is **not** a sandbox. What
runs there runs under your own account: it can open your files, use your network and see your other programs. Only its browser
profile is separate. A worker on another computer (`ssh …`) can do there what the account you gave it can do.

For work that must not reach your files, use another account, another computer or a virtual machine. Jester doesn't make one.

## Background work

- **In a browser tab:** the extension works in a tab of its own, in your browser. That tab is signed in where you are.
- **In a Windows program:** Jester uses the interface for screen readers, in the program you named, also when its window is hidden
  behind others. You may not see it happen; approvals still come up on the pill and wait for your click. Programs that run as
  administrator can't be reached.
- The safety rules, blocked apps and limits are the same as in front.

## Your phone

- Nothing listens until you connect a phone. Then the computer listens on port 47832, on **all** its networks, and answers only a
  paired phone: TLS 1.3, a certificate the phone remembers, a secret of each phone. The code for pairing works once, for five minutes
  and five tries.
- Away from home is off until you turn it on. Over **Tailscale** (or another VPN) nothing is open to the internet, but every device in
  that private network can reach the port and must still pass the checks above. Whoever controls your Tailscale account can add devices
  to it; they don't get the phone's secret. With a forwarded port, the whole internet can knock.
- **A paired phone is trusted like you:** it can start tasks and, unless you turn it off, approve steps with a tap. Its screen lock
  protects your computer too. Lost it? **Tools… → Phone → Forget**, on the computer.

## What is kept

- Memory, task lists, schedules, skills, logs and history are encrypted (AES-256-GCM). The key is in the system's keychain, or in the
  Keystore on Android. This protects copies, backups and other users. It does not protect against a program that runs as you: it can ask
  the keychain for the key as Jester does.
- Without a keychain these files stay plain, and *Settings → Privacy* says so.
- Not encrypted: the settings file, `mcp.json` (with keys that found no keychain; only your account can read it), files Jester made for
  you, and log screenshots, which are off unless you turn them on.
- If the key is lost, the files can't be opened again. Jester has no copy.

## What leaves the computer

What the model you chose needs: your words, the text of the screen, and screenshots if it can see. See *Privacy* in the
[README](README.md#privacy). There is no Jester server and no telemetry.

## Check a download

Download Jester only from its [Releases page](https://github.com/Projectmonetspace/Jester/releases). The package called `jester` on PyPI
is another project. Every file since 0.6.0 comes with a signed proof of where it was built
([how to check it](docs/SETUP.md#check-a-download)).

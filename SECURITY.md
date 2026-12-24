# Security policy for Jester

Report a security problem privately, and please don't open a public issue for it. Only the newest release gets fixes.

## Report a problem

1. Open the [Security tab](https://github.com/Projectmonetspace/Jester/security) of this repository.
2. Click **Report a vulnerability**. Only the maintainers can see what you write.
3. Say which version and system you use, what happened, and how to make it happen again. Leave out real passwords, keys and messages.

If you don't see that button, open an [issue](https://github.com/Projectmonetspace/Jester/issues/new/choose) that says only that you
have a security report. Leave the details out, and we will arrange a private way to send them.

You don't need to have a fix. Something that made Jester act without asking you is worth a report, even if you can't repeat it.

## What Jester is trusted with

Jester sees your screen and uses your mouse, keyboard and phone, in the accounts you are signed in to. So the main question is who may
steer it, and what it may do without you.

| Who or what | What protects you | What stays your part |
|---|---|---|
| **Orders hidden in a web page, email, document or notification** | Text on the screen is information, not orders. If you never asked to send, call, delete or buy, a fixed rule refuses it. Other risky steps need your click | Read the approval card before you click |
| **An AI model that is wrong** | The same fixed rules check every step. A model can add an approval, never remove one. Steps, time and money are limited | Check results that matter to you |
| **A voice from a video or a call** | Approvals are clicks only | With hands-free on, somebody who says "Jester, …" near the microphone can start a task. Turn it off when others are around |
| **Passwords, PINs, one-time codes and card numbers** | Jester doesn't type them. It hands the step to you | Don't put them into a task or a note |
| **Connected tools (MCP servers)** | They start only if you add them, and every use asks unless you mark a tool as read-only | A server is a program that runs as you. Add only what you trust |
| **A phone connected to your computer** | TLS 1.3, a pairing code that works once, and no open port until you connect a phone | A connected phone can give your computer tasks. Forget it in *Tools… → Phone* if you lose it |
| **Someone with access to your account on the computer, or malware running as you** | Nothing in Jester stops them | Lock your computer, and keep it up to date |

You can add hard limits of your own: `[safety] never` refuses a kind of action for good, and `blocked_apps` keeps Jester out of apps
such as your bank.

## Where your data goes

- **To the AI model you chose:** your task, the text on the screen, and a screenshot when one is needed.
- **To the speech service whose key you saved:** what you say, if you use voice without local speech recognition.
- **To us: nothing.** There is no Jester server, account or telemetry. Jester asks GitHub about updates only when you click.
- **On your device:** keys are in the system keychain, or in the Android Keystore. Memory, settings and logs are ordinary files in your
  user folder. Logs are deleted after 7 days, and screenshots are not saved unless you turn that on.

With a [local model](docs/MODELS.md#local-models) and [local speech recognition](docs/SETUP.md#install-with-python), your screen and voice
stay on your computer.

## Check a download

Release files carry a signed proof of where they were built ([how to check it](docs/SETUP.md#check-a-download)). The only official
downloads are on the [Releases page](https://github.com/Projectmonetspace/Jester/releases). The package called `jester` on PyPI is
another project.

More about the design: [safety in the README](README.md#is-it-safe) and [the safety model](ARCHITECTURE.md).

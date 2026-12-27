# Jester FAQ: common questions about the open-source AI computer assistant

Short answers about what Jester is, what it costs, which models it runs and how safe it is.

## What is Jester?

Jester is a free, open-source AI assistant that sees your screen and operates your computer or Android phone for you. You type or say
a task, and it clicks, types and scrolls in the apps you already have.

## Is Jester free?

Yes. The app is free and open source under Apache-2.0. You pay only for the AI model, if it isn't free: about $0.0002 for a short task
with the default models ([measured](RESULTS.md)). Local models and Gemini's free tier cost nothing.

## Is there a free, open-source alternative to OpenAI Skydive?

Yes. Jester is one, and there are others, such as Opensky, Freefall and DeskDive. Jester's own strengths are any AI model and one
assistant for computer and phone. Skydive is faster. [Compare them](COMPARISON.md).

## Which AI models can I use?

Any of them: OpenAI, Claude, Gemini, DeepSeek, Qwen and hundreds more with one OpenRouter key, or their own keys. Local models run
through Ollama, LM Studio or any OpenAI-compatible server. [Set up a model](MODELS.md).

## Can I use Jester with Ollama or another local model?

Yes. Choose it in *Settings → Models*; you need no key. Small models make more mistakes, so use the largest your computer runs well.
[Local models](MODELS.md#local-models).

## Does Jester work with uncensored models?

Yes. Jester adds no content filter of its own. Its action rules stay on: sending, buying and deleting still wait for your click.
[Uncensored models](MODELS.md#uncensored-models).

## Does it run on Windows, macOS, Linux and Android?

Yes, with differences. Windows, Linux with X11 and Android 11 or later have downloads. For Macs with Apple silicon there is one when
the release lists it, or run it from source; nobody has tried it on a real Mac yet. Wayland is limited, and there is no version for iPhone. [Setup guide](SETUP.md).

## Is it safe to let an AI control my computer?

It is safer with limits, and never without risk. Jester asks before it sends, calls, deletes, buys, submits or changes settings, and
only your click approves. It never types passwords, PINs or card numbers. Start with small tasks and watch.
[What Jester protects](../SECURITY.md).

## Can a web page trick Jester?

Jester treats text on the screen as information, not as orders, and refuses to send, call, delete or buy if you never asked for it. In
our tests it followed none of the planted orders ([results](RESULTS.md)). No AI agent can promise that this always works, so approve
only what you understand.

## What does Jester send to the internet?

Jester has no server, no account and no telemetry. The AI model you chose gets your task, the text on the screen and, when needed, a
screenshot. Card numbers, codes, written passwords and keys are hidden first, as well as a filter can. Your own device listens for
"Jester"; only what you say after that goes to the speech service whose key you saved. With a local model and
[local speech recognition](SETUP.md#install-with-python), both stay on your computer.

## How fast is it?

Short tasks took 1 to 18 seconds in our tests, and simple commands such as "open YouTube" run at once without a model. Most of the time
is spent waiting for the model. [Times for each task](RESULTS.md).

## Can I use Parallel Tasks and Swarm by voice?

Yes. With the source build after 0.7.1, use Act mode, Stay ready and the Chrome or Edge extension.
For one background lookup, say “Jester, in the background, find bike shops in Pune”. To run two web tasks,
enable Swarm in **Tools → Parallel tasks**, say “Jester, swarm”, then give the first and second tasks when prompted.
A paired Android phone can start the same tasks on the computer. [Voice controls](BACKGROUND.md#voice-controls).

## Why is Swarm disabled?

Swarm starts off. It requires at least four logical processors, 7.5 GiB usable RAM and 3 GiB available RAM.
Pentium, Celeron and unknown hardware stay disabled. One background task can still work.
[Setup and recordings](BACKGROUND.md#parallel-tasks) · [Live website test](SWARM-BENCHMARK.md).

## Can I talk to it? Does it understand Hindi?

Yes to both. Start with "Jester, …", or hold **Ctrl+Alt+V**. It understands English, Hindi and Hinglish, and can read its answers
aloud. [Voice](SETUP.md#5-using-jester-on-a-computer).

## How do I stop it?

Press **Esc twice**, click **Stop** on the pill, or say "stop". On Android press volume-down twice. Moving the mouse or touching the
screen while Jester acts pauses it.

## Why does it say "No model is set up yet"?

Jester found no key and no local model. Paste a key in *Settings → Providers*. If you named a server or a key yourself, check the
spelling. [Your own server](MODELS.md#your-own-server).

## Why did it stop at the spending limit?

A task may cost $0.05 and a day $1.00 unless you change it. Change that in *Settings → Behaviour*. If your
own server asks for a key, Jester assumes a high price until you add `billing = "free"`.

## Why can't I install Jester with pip and its name?

On PyPI the name "jester" belongs to another project. Use the [download or the tested commands](SETUP.md#install-with-python) instead.

## Why isn't it on Google Play?

Google Play restricts apps that use Accessibility to control the phone. Install the APK from GitHub Releases.
[More about it](ANDROID.md#why-not-google-play).

## Is Jester made by OpenAI?

No. It is an independent project by [Project Monet](https://projectmonet.org/) and has no connection to OpenAI.

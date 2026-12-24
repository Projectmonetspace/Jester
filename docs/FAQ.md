# Jester FAQ: common questions about the open-source AI computer assistant

Short answers about what Jester is, what it costs, which models it runs and how safe it is.

## What is Jester?

Jester is a free, open-source AI assistant that sees your screen and operates your computer or Android phone for you. You type or say
a task, and it clicks, types and scrolls in the apps you already have.

## Is Jester free?

Yes. The app is free and open source under Apache-2.0. You pay only for the AI model, if it isn't free: about $0.0003 for a short task
with the default models ([measured](RESULTS.md)). Local models and Gemini's free tier cost nothing.

## Is there a free, open-source alternative to OpenAI Skydive?

Yes. Jester is one, and there are others, such as Opensky, Freefall and DeskDive. Jester's own strengths are any AI model and one
assistant for computer and phone. Skydive is faster. [Compare them](COMPARISON.md).

## Which AI models can I use?

Any of them: OpenAI, Claude, Gemini, DeepSeek, Qwen and hundreds more with one OpenRouter key, or their own keys. Local models run
through Ollama, LM Studio or any OpenAI-compatible server. [Set up a model](MODELS.md).

## Can I use Jester with Ollama or another local model?

Yes. Name the model in the config file; you need no key. Small models make more mistakes, so use the largest your computer runs well.
[Local models](MODELS.md#local-models).

## Does Jester work with uncensored models?

Yes. Jester adds no content filter of its own. Its action rules stay on: sending, buying and deleting still wait for your click.
[Uncensored models](MODELS.md#uncensored-models).

## Does it run on Windows, macOS, Linux and Android?

Yes, with differences. Windows, Linux with X11 and Android 11 or later have downloads. On a Mac, run it from source; it hasn't been
tried on a real Mac yet. Wayland is limited, and there is no version for iPhone. [Setup guide](SETUP.md).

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
screenshot. Speech goes to the service whose key you saved. With a local model and
[local speech recognition](SETUP.md#install-with-python), both stay on your computer.

## How fast is it?

Short tasks took 4 to 24 seconds in our tests, and simple commands such as "open YouTube" run at once without a model. Most of the time
is spent waiting for the model. [Times for each task](RESULTS.md).

## Can I talk to it? Does it understand Hindi?

Yes to both. Start with "Jester, …", or hold **Ctrl+Alt+V**. It understands English, Hindi and Hinglish, and can read its answers
aloud. [Voice](SETUP.md#5-using-jester-on-a-computer).

## How do I stop it?

Press **Esc twice**, click **Stop** on the pill, or say "stop". On Android press volume-down twice. Moving the mouse or touching the
screen while Jester acts pauses it.

## Why does it say "No model is set up yet"?

Jester found no key and no local model. Paste a key in *Models and keys…*. If you use your own server, it also needs a `key_env` line,
even when the server asks for no key. [Your own server](MODELS.md#your-own-server).

## Why did it stop at the spending limit?

A task may cost $0.05 and a day $1.00 unless you change it. With your own server, add `billing = "free"`; otherwise Jester assumes a
high price. Change the limits under `[limits]` in the config file.

## Why can't I install Jester with pip and its name?

On PyPI the name "jester" belongs to another project. Use the [download or the tested commands](SETUP.md#install-with-python) instead.

## Why isn't it on Google Play?

Google Play restricts apps that use Accessibility to control the phone. Install the APK from GitHub Releases.
[More about it](ANDROID.md#why-not-google-play).

## Is Jester made by OpenAI?

No. It is an independent project by [Project Monet](https://projectmonet.org/) and has no connection to OpenAI.

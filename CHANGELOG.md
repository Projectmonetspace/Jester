# Changelog

What changed in each version of Jester, newest first. Downloads are on the
[Releases page](https://github.com/Projectmonetspace/Jester/releases).

## [0.14.5](https://github.com/Projectmonetspace/Jester/releases/tag/v0.14.5) (2027-01-02)

After somebody signed in with their ChatGPT plan on a real Windows PC and had no model to choose from.

- **Signed in with ChatGPT, but no models to choose from.** Jester said “press Test”, and Test asked OpenAI for the models, counted them and threw them away. Now Test puts them in the list, **Use for everything** asks for them by itself, and there is a **Try again**.
- **Jester says why OpenAI gives no list**, with OpenAI's own code: it doesn't let this account be used in other apps, the sign-in has ended, the plan's limit is reached, or it can't answer at the moment. Before, all of this was “couldn't be listed yet”.
- A short failure at OpenAI is asked again. Trouble with another provider's list, or a list that can't be written to disk, no longer costs you the ChatGPT models, and if they are missing, Settings asks again instead of waiting a day.

**If OpenAI refuses your account**, this version can't change that: it tells you so, and [what you can do](https://github.com/Projectmonetspace/Jester/blob/v0.14.5/docs/MODELS.md#your-chatgpt-plan).

**How it was tried:** with the answers that OpenAI's documentation describes, good and bad, and all tests on Windows, macOS, Linux and Android.

**Not checked** — a real ChatGPT plan, what OpenAI answered on that PC, and this version by hand on a real PC, Mac or phone.

## [0.14.4](https://github.com/Projectmonetspace/Jester/releases/tag/v0.14.4) (2027-01-02)

Full access now really can mean the whole computer, if you say so, and a connected program that is stuck can help itself.

- **Restart as administrator**, next to Full access under Tools → External agents → Manage (Windows). Windows asks you, then Jester starts again with these rights, and your connected programs can also use Task Manager, installers and other windows of administrators. It lasts until you quit Jester. Programs that Jester opens in that time get the same rights, and the page says so.
- **The Tools window can be minimized and made full-screen.** It, Settings and the setup window fit your screen, so **Done** is no longer behind the taskbar.
- **A guide for connected programs.** When Codex or Claude Code doesn't know how to go on, it can read [how Jester is used and what each error means](https://github.com/Projectmonetspace/Jester/blob/main/spec/agent-guide.md): on the web, or from Jester itself without the internet.
- **Report a problem.** The connected program can write the report for you, or you open it under “Something doesn't work?”. You read it, change it, and send it on GitHub yourself. Nothing is sent without you, and a connected program can't press anything in Jester's own windows.
- **After an update Codex may not find a new tool.** It keeps the list of tools that a conversation began with. Jester now tells it what to say to you: close it, open it again, start a new conversation.
- **No needless questions in documents.** Enter in a spreadsheet with a “Share” or “Comment” button was taken for sending, and the Format menu for formatting a disk.
- **Linux:** LibreOffice Calc no longer freezes while a program looks at a sheet, and sheets are read about twice as fast. Without a compositor the screen could go black for up to three seconds; fixed. The same letter twice arrives twice: a height of 599.1 was written as 59.1. A folder that belongs to another account no longer stops every app from opening.

**How it was tried:** the button, the report window and the hand-over from one Jester to the next on GitHub's Windows 11 and Windows Server machines. All tests on Windows, macOS, Linux and Android. And one big task by a real Claude Code through Jester on Linux, [recorded in one piece](https://github.com/Projectmonetspace/Jester/blob/v0.14.4/docs/PHASE-6.md#one-big-task-recorded).

**Not checked** — Windows' own question after the button (those machines are administrators already and aren't asked), and this version by hand on a real PC, Mac or phone.

## [0.14.3](https://github.com/Projectmonetspace/Jester/releases/tag/v0.14.3) (2027-01-02)

After a real Codex on a real Windows PC was asked what slows the laptop down, opened Task Manager, and couldn't say.

- **“What is slowing down my laptop?”** A connected program can now ask Jester: processor, memory, disk, battery, and the programs that use the most, measured for one second. Nothing is opened for it. It gets names of programs and numbers, also of programs in the background, but not of those you never want shown. It is off unless you share your screen with that program.
- **Task Manager and other windows with administrator rights** can be minimized, brought back and closed. Windows ignored Jester's way of asking, and Jester said “Opened Task Manager” while it stayed minimized.
- **No more “done” for a click that never arrived.** Windows doesn't let ordinary programs click or type in such a window, or anywhere else while it is in front. Jester now says so before it tries, and the connected program is told that this step is yours.
- “Show the desktop” says when a window that can't be minimized is still in front.

**How it was tried:** with a real Task Manager on Windows 11 and Windows Server (GitHub's machines), Jester without administrator rights. Two busy programs were named first, with the right share of the processor. gpt-4.1-mini, asked “can you check whats slowing down my laptop??” once, took the new tool; with the words of 0.14.2 it looked at the screen.

**Not checked** — Codex's own model with the new tool, and this version by hand on a real PC, Mac or phone. On a Mac and on Linux the numbers have a test, not a long trial.

## [0.14.2](https://github.com/Projectmonetspace/Jester/releases/tag/v0.14.2) (2027-01-02)

For programs connected under **Tools → External agents**, after a real Codex on a real Windows PC had to be told “use the cursor” and “look at the live view”.

- **They know by themselves what they can do.** The first thing Jester tells a program is now that it sees your screen and has your mouse cursor and keyboard, and that it should look, act and check without being told which tool to use. `jester_info` says what you allow at this moment and how to use it, and where you can change it.
- **Calculator, Settings and other Store programs are found by the name you see.** Windows calls all of them the same inside, so “No open calculator window found” came back with the Calculator on the screen.
- **Show the desktop.** One step minimizes every window. Programs you blocked stay as they are, and so does a question Jester is asking you. What is seen then is called the desktop, not “an Explorer window”.
- With several windows of one program, minimize and restore take the front one that fits and say how many more there are, instead of giving up.
- Asked for the whole screen, Jester answers with a picture, if you share it. Programs are told to describe pictures, not to paste their data into the chat.

**How it was tried:** finding, minimizing and restoring the Calculator, showing the desktop and recognising it, over the real connector on Windows 11, Windows Server (GitHub's machines) and Linux. On GitHub's Mac, “show the desktop” left one of three programs open at first, the empty desktop couldn't be looked at, and once a hidden program didn't come back. All three are corrected. A small OpenAI model, asked six everyday questions, said with the old words that it couldn't see the screen; with the new ones it went to Jester's tools for all six. That is one model and a small sample.

**Not checked** — Codex's own model with the new words, and this version by hand on a real PC, Mac or phone. What was open in 0.14.1 still is.

## [0.14.1](https://github.com/Projectmonetspace/Jester/releases/tag/v0.14.1) (2027-01-02)

Two faults fixed under **Tools → External agents**. Nothing else has changed.

- **Manage could open squashed, with nothing readable in it.** It happened after **Look again**: the card kept the height it had. Now it opens fully and the page scrolls.
- **An old connection is replaced with one click.** A program that still has the entry of 0.13 or older shows **Replace old entry**. Jester changes it itself; you open no file and paste nothing. The rest of the program's settings stays, and a copy is kept. **Repair** and **Reconnect** are one click now too.
- **An old entry in a project folder no longer wins.** Codex and Claude Code read a file in the folder they work in before the one for everywhere, so Jester could show *Registered* although the old entry was used there. The same click takes those out.
- **What to do now** stands on the card, in numbered steps, until the program has used Jester.
- A program that still has the old entry is told which button you need to press, instead of only that a server failed.

**How it was tried:** the real Codex and Claude Code, given the entry 0.13 told people to paste, for everywhere and in a project folder, used the new one there after one click on Linux, Windows 11 and Windows Server (GitHub's machines). The squashed card came back every time on Linux with 0.14.0, and no longer does.

**Not checked** — The two faults were reported from a real Windows 10 PC; the fixes haven't been tried there yet. Nobody has tried this version by hand on a real PC, Mac or phone. What was open in 0.14.0 still is.

## [0.14.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.14.0) (2027-01-02)

Codex, Claude Code, Cursor, OpenCode and OpenClaw can use your computer through Jester: see the screen, click, type, and check the result. You connect each one once, with two clicks. [How it was measured, with all failures](https://github.com/Projectmonetspace/Jester/blob/v0.14.0/docs/V0.14.md).

**Connect once, then one click**

- **Tools → External agents** finds these programs and shows a card for each: Connect, Renew access, Disconnect, Repair, Remove. It says what it will write, changes only its own entry, and keeps a copy of the file as it was.
- **No more copying a configuration, and no key in it.** When access has ended, **Renew access** is one click; the program needn't start again.
- **Six ticks show how far a connection got.** *Verified* appears only after the program itself asked Jester for something.
- The configuration stays right after an update, and after you move a portable copy and start it once.
- **You have to connect once more:** sessions copied from 0.13 and older end with this version.

**Who thinks, and what it sees**

- **Direct Control** (the start): the connected program thinks, Jester is its eyes and hands. No model of yours is asked, and you need no key in Jester. **Hybrid** may hand over whole jobs, **Jester Agent** always does.
- **The screen is off until you turn it on**, per program: on demand, after every action, or a live view for programs that can follow one. It gets the window in front, not the whole screen, and a picture only where the list of buttons isn't enough.
- Never shown: Jester's own windows, password managers, online banking, and what you name. A bar with **Stop** is there while a program may see your screen.
- **Up to ten steps in one call**, answered with the screen afterwards. Also: waiting for a change, the web page in front, its error messages if you allow that, and your paired phone after a yes on the phone.

**One provider for everything**

- **Settings → Providers → Use for everything:** one provider does every job it can, and nothing goes to another. What it can't do is said. With a ChatGPT plan that is speech; a small model on your computer can hear you instead (English).
- **Changed for everyone:** if your speech model fails, Jester no longer goes on to another company's by itself. Allow it under Privacy if you want that.

**Fixed on a Mac:** Jester's own bar took the keyboard away from the program a task was using. It stays there now.

**How it was tried:** the real Codex, Claude Code, OpenCode, OpenClaw and Cursor's command-line program were connected, renewed, repaired and removed on Linux, Windows 11, Windows Server and macOS (GitHub's machines). Their models were played in most runs, because real ones need an account. With a real model thinking in OpenCode, 847 × 36 was worked out on the real Calculator by clicking: three calls, the right result on the display, no model call by Jester. A smaller model couldn't do it: it mixed up the buttons.

**Not checked** — Nobody has tried this version by hand on a real PC, Mac or phone; it ran on Linux and on GitHub's machines. Also open: a Pentium, a restart of the whole computer, the windowed Cursor app, and a real ChatGPT plan.

## [0.13.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.13.0) (2027-01-01)

Simple work without an AI model, external agents that don't wait, and the findings of the last audit. [How it was measured, with all failures](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/V0.13.md).

**Simple work is done without a model**

- **Sums**, also shown in the calculator program, **opening programs, windows, one web address and plain file work** no longer ask an AI model when your request is exactly that. "Open Calculator and calculate 847 × 36" from Codex on a real Windows 11: 0.7 s with Calculator open, 1.4 s from closed, no model call (GitHub's machine, without the time for your answer and without Codex's own thinking). On the phone this holds for sums.
- **On Windows, what Jester typed could be lost** while Calculator was still opening, and the task then went to a paid model without a word. Jester now waits for its display, looks only at that display and not at the list of earlier sums, and tries again. Ordinary ways to say it are understood too.
- A wrong answer is less likely: Jester reads the calculator's display and compares it with its own result.

**External agents**

- **Single steps as tools:** sum, program, window, click, text, keys, browser, files. The agent gets the result in the same call.
- **Three buttons decide how often you are asked**, for everything a program sends:
  - **Ask for approval:** one question per task. It covers the simple steps that belong to it, and the answer.
  - **Approve for me:** low-risk work begins by itself. You are asked about what is risky or private.
  - **Full access:** you allow it once, for 15, 30 or 60 minutes. Then no routine questions.
- Deleting, replacing, closing, sending, paying, passwords, terminal commands and what may be private are still asked, once each, in every mode. The page shows what is allowed and for how long, with **Revoke access** and **Stop everything now**, which is in the tray menu too.
- **Codex and Claude Code no longer ask a second time.** What Jester gives you to connect them leaves the questions about its tools to Jester. **Copy the configuration again** for that.
- **Nothing goes to a paid model by itself.** If a simple step fails, the program is told so, and only it can ask for a model.
- **Several requests at once**, from up to four programs, each with its own number. One has the mouse; the others wait, and sums and files are done beside it. A weak computer does fewer at once.
- Each answer says where the time went, how often you were asked and by which part of Jester.
- The cost is always a number. Calls whose price isn't known are counted beside it.

**From the audit of 0.12.1**

- One request has **one spending limit**: planning, its parts, retries and another company's model share it.
- **History:** too old is never shown, kept or shared, also while the page is open. Nothing is sent before both devices said yes; **both need this version for it**. Without a keychain nothing is kept unless you allow an unencrypted file.
- **Updates:** a swap that was interrupted, also by a power cut, is put right at the next start.
- **Files:** a file that another program made meanwhile is never overwritten.
- **Lists of businesses** read no more websites than you allowed, need two signs that a website is the right one, and say for every contact where it is from.
- **Several tasks from one request:** pausing and stopping hold for all parts, also for one that is just starting. A request is split only if you ask for it or if it should be clearly faster.
- **The phone's own model** gets the whole request. A place trigger that Android refuses is said and tried again.
- **Voice:** "new job" and the like are no longer taken for "new tab" (37 of 402 such sentences before, none now, synthetic voices).
- An open History page uses 0.3% of a processor core, before it 8.7%. Weak computers read fewer websites at once.

**On a real Windows PC**, with Codex and its own model: Calculator and a sum took 7 s of Jester's work, no model and no cost (26 s and 5 model calls before). That was the second try. In the first, the single-step tool stopped after 28 s because Calculator didn't come to the front; it did no sum and cost nothing. Two tasks at once, cancelling and a question also worked there.

**Not checked** — Why Calculator didn't come to the front on that PC: it is not fixed. A Pentium, a Mac or phone by hand, a real microphone, and an update between two releases on a real PC.

## [0.12.2](https://github.com/Projectmonetspace/Jester/releases/tag/v0.12.2) (2027-01-01)

**Please update: with earlier versions, "close the tab" could close every tab in your browser.**

- **"Close the tab" closed every tab in the browser.** After one was closed, the next came to the front, and the AI model took that for the tab you meant, and closed it too. Now:
  - "Close the tab", "tab band karo" and the like close the tab in front with one key press, without a model, and that is the end of it.
  - Whatever a model does, Jester counts. It closes as many tabs or windows as your words ask for. One more is refused, or you are asked first if your words don't say how many. "Close all tabs" still closes all.
  - Jester no longer sends a finished task back to work because the model described what it saw as `tab "Mail" (selected)`. That could start the chain.
- **External agents** shows the steps for each program: Claude Code, Codex, Cursor, OpenCode, OpenClaw and others. For Claude Code and OpenCode there is **Copy start command**: paste it in PowerShell or a terminal and the program starts connected to Jester. Its own settings stay as they are, and the file with the temporary key is deleted when the session ends.
- **Going back after an update:** if no key is saved, setup opens by itself after an update, and its About page didn't show "Go back" until you pressed "Check for updates". It does now.

**Not checked** — The tab fault was found on a real Windows PC with Chrome; the fix was tried in Chromium on Linux, and on GitHub's Windows and Mac machines only by the automatic tests. Nor were the PowerShell commands tried on Windows. A close button that has no name, isn't on a tab and isn't called one by the model isn't counted. What 0.12.1 lists as not checked is still open. [All runs](https://github.com/Projectmonetspace/Jester/blob/v0.12.2/docs/BUILD-STATUS.md#2027-01-01-utc--close-the-tab-closed-them-all).

## [0.12.1](https://github.com/Projectmonetspace/Jester/releases/tag/v0.12.1) (2027-01-01)

**Please update: this version closes a gap in the questions Jester asks.** Otherwise it makes what 0.12.0 brought faster and more reliable. Tested on Linux and on GitHub's machines, not by hand on a real Windows PC, Mac or phone.

- **What you approved once is asked about again** if Jester wants to do it a second time in the same task. Until now, when only its AI model had said that a button needs your approval ("Save entry"), the model could call the same button harmless the second time, and Jester pressed it without a question. Buttons that Jester itself knows, such as Send, Delete or Buy, were always asked about. Jester also repeats a save less often when a page shows no sign that it worked; it still happens.
- **Local models with Ollama** lost the beginning of long questions without a word, your request included. Jester now says how much room it needs, on the phone too, and never lets a question be cut. The setup guide offers versions of the 4B, 8B and 30B models that answer at once; the 4B ones it offered before could never pass its own check.
- **Everyday orders by voice** act sooner: a median of 420 ms after you stop speaking, before it 807 (synthetic voices, Linux).
- **Short commands** are no longer lost by the first speech model in the list: it lost 14 of 40 in our test, the newer one that now comes first none.
- **Prefer my voice** leaves out 87% of other people's 3-second sentences, before it 69%, and kept all of the owner's in the recordings. You don't have to teach it again.
- **Lists, dates and sliders on older web pages** can be clicked, and are set in one step.
- **One request, several tasks** works with the default model: 17 to 19 of 20 test requests are split, before it 1. On small look-ups it costs about half but takes longer than one task, so it stays off until you turn it on.
- **Lists of businesses** survive a short trouble of the map service.
- **External agents** get the answer when a task ends, without asking again and again.

**Not checked** — A real Windows PC, Mac or phone, a real microphone, signing in with a real account, the 8B and 30B local models, any local model with a graphics card, a private calendar link, battery use, and an update from 0.12.0 to this version from inside Jester, which is the first one possible. Local models without a graphics card are slow and make mistakes: the 4B one did 4 of 6 simple simulated tasks. [What was measured](https://github.com/Projectmonetspace/Jester/blob/v0.12.1/docs/BUILD-STATUS.md#tuning-first-round).

## [0.12.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.12.0) (2026-12-31)

**Nobody has tried this version by hand on a real Windows PC, Mac or phone yet.** It adds a lot at once, tested on Linux and on GitHub's machines. Most of it is off until you turn it on.

**What changes by itself**

- **Jester asks before another company gets your work.** When your model's company can't answer, a card names the next one and what it would get. Until now Jester went on to the next one in your list without a word. *Settings → Privacy* has the rule, on the phone too.
- **Your words on the pill** while you speak, from a small recogniser on your computer, if you got its files. An app that opened too soon goes away again when you change your mind. On a Mac it stays open.
- **Browser orders are faster.** "New tab" and the like took a median of 4 ms from the words to the key press, before it 116, in Chromium on Linux (24 trials before, 30 after, all right). Speech recognition is not in that number. "Go back" now presses the key that Mac browsers use; not tried on a Mac.
- **Twelve everyday orders by voice** ("Jester, new tab", "Jester, volume up") send no sound when hands-free is on and your computer is sure it understood. English only. In synthetic voices of 40 people it understood 336 of 480, and carried out one that wasn't said in 5 of 1,920 recordings, which is why only harmless orders are in.
- **OpenClaw** can use the configuration that External agents copies. The one from 0.11.0 and 0.11.1 didn't work there.

**On the computer, when you want it**

- **Updates inside Jester.** *Settings → About* gets a new version, proves that it was built from this repository, tries it, and puts the old one back if it doesn't start. This works from 0.12.0 on; install this version by hand.
- **One request, several tasks.** "Find three flights to Goa, check the weather there and put both into trip.xlsx." The parts run side by side, share what they found, and never write the same file. [How to turn it on](https://github.com/Projectmonetspace/Jester/blob/v0.12.0/docs/BACKGROUND.md#several-tasks-in-one-request).
- **Lists of businesses in Excel**, checked on their own websites. Asked for 100 dental clinics in Pune, it found 88 and could confirm 8 of them. What is missing stays empty and is counted.
- **Sign in** with OpenRouter, or use your ChatGPT plan. A Claude plan can't be offered: Anthropic doesn't allow it.
- **Prefer my voice.** Hands-free leaves out sentences that are clearly someone else's. On recordings it kept all 66 sentences of the owner and left out 206 of 300 from others. It is not a lock.
- **A morning briefing** by itself, with your appointments and reminders. No AI model reads them.
- **Larger local models** that see the screen, offered by the memory your computer has free.

**On the phone, when you want it**

- **A model on the phone itself.** After a download of 0.5 or 2.5 GB, Jester answers questions without internet. With the larger one, for phones with about 6 GB of memory, it also takes simple steps. It makes many more mistakes than the models online. [What it can do](https://github.com/Projectmonetspace/Jester/blob/v0.12.0/docs/PHASE-7.md#a-model-on-the-phone-itself).
- **"When I get home, …" and "when I get a notification from …"** Each needs an Android permission of its own, which Jester asks for only when you make such a schedule.

**On both:** a **history** of what you asked and what Jester answered, off until you choose how long to keep it. Shared between paired devices only if you want, and deleted on both.

**Not checked** — Beside the devices above: a real microphone, signing in with a real account, a ChatGPT plan in use, the larger local models, how well a real model splits a request, an update from one published version to the next, a private calendar link, and battery use of the phone features. [What is built and what is still to be shown](https://github.com/Projectmonetspace/Jester/blob/v0.12.0/docs/ROADMAP-1.0.md#where-it-stands-2026-12-31).

## [0.11.1](https://github.com/Projectmonetspace/Jester/releases/tag/v0.11.1) (2026-12-31)

**Please update, whichever version you have.** This one closes a gap in the question Jester asks before it sends or deletes. The gap is in every earlier version. It also has the downloads that were missing: the Android app, which 0.11.0 lacks, and the Mac app, last seen in 0.8.0.

- **Safety: a key by another name.** An AI model that answered `mod+enter` instead of `ctrl+enter` could send an email in Outlook without the question that belongs to it. Jester now knows every name its key driver takes, on the computer and on Android. We found it in a test with a simulated Outlook. We know of no case where it happened to someone.
- **The start waits for no network.** Before the pill came, Jester asked the network for the computer's own name. Where nothing answers, that waits: 36 seconds on GitHub's Mac test machine, now 0.9 to 1.5.
- **External agents.** A session ends after its hour even if the computer slept. The copied key leaves the clipboard when the session ends, unless you copied something else since. A refused program is told why. Claude Code, Codex, OpenCode and the official Python MCP SDK connected on Linux.
- **Two tasks at once.** When memory is short, the second task now also waits if the first is only just starting. It could take one step before.
- **More orders without an AI model**, on the computer: "new tab", "next tab", "previous tab", "reopen the closed tab", "reload the page", "volume up", "volume down", "next song" and "previous song", also in Hindi and Hinglish. The browser ones work while a browser is in front. [The list](https://github.com/Projectmonetspace/Jester/blob/v0.11.1/docs/USING.md#quick-commands-that-need-no-ai-model).

**Measurements** — [24 browser orders in Chromium](https://github.com/Projectmonetspace/Jester/blob/v0.11.1/docs/data/phase1-shortcuts.csv) on Linux: all 24 right, no model calls, a median of 116 ms from the words to the key press. Speech recognition is not in that number, and our goal is 50 ms. [How it was measured](https://github.com/Projectmonetspace/Jester/blob/v0.11.1/docs/PHASE-1.md#everyday-orders-that-are-one-key-press).

**Not checked** — Nobody has tried this version by hand on a real Mac, Windows PC or phone; the tests ran on GitHub's machines. Whether the volume and song keys reach your player is untested. "Go back" on a Mac still presses Option+Left, which Mac browsers don't take for back. Cursor and OpenClaw are untested with External agents, and so are the packaged Windows and Mac apps with a real client.

## [0.11.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.11.0) (2026-12-31)

Open **Tools → External agents** to let a local MCP client request tasks. Start a session and use **Copy configuration**. The preview hides a temporary key. Keep the copied configuration private. Each task requires approval. **Tools → Connections** still lets Jester call other MCP servers.

**Tools → Parallel tasks** shows hardware limits, research model choices and estimates. With automatic research enabled, supported public comparisons can use two readers without a special command. The pill shows active tasks. Maps results require review before Excel export and may be incomplete. Android adds camera question review and paired conversation sharing.

**Measurements** — For 1,000 labels the warm median for four simulated speech updates on a Linux JVM fell from 15.150 to 9.777 ms. The local desktop router matched 34/34 prepared cases, up from 19/34. These measure components. Phone and Pentium end-to-end latency remain unverified.

[Feature guide](https://github.com/Projectmonetspace/Jester/blob/v0.11.0/docs/TRY-1.0.md) · [Raw matcher measurements](https://github.com/Projectmonetspace/Jester/blob/v0.11.0/docs/data/android-match-candidate.csv) · [Routing before](https://github.com/Projectmonetspace/Jester/blob/v0.11.0/docs/data/routes-pairs-before.csv) · [Routing after](https://github.com/Projectmonetspace/Jester/blob/v0.11.0/docs/data/routes-pairs-after.csv) · [Open work](https://github.com/Projectmonetspace/Jester/blob/v0.11.0/docs/ROADMAP-1.0.md)

**Validation limits** — The full local regression run did not pass cleanly. The final session authentication changes have no completed local test run. Check the [release workflows](https://github.com/Projectmonetspace/Jester/actions) for platform results.

## [0.10.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.10.0) (2026-12-29)

Jester can split more public comparisons without a special command. Enable Swarm and automatic research in **Tools → Parallel tasks** on a supported computer. Try “Compare Jester and OpenUltron”. Workers share browser sign-ins and extra calls can cost more. Economy mode limits new background work. Pentium and Celeron PCs keep single-task operation.

This release also adds opt-in Windows app queues, a private local MCP interface for approved minimize requests, contextual reminders and checksum-verified model downloads. Android can prepare a speech connection without blocking transcription. The Linux browser extension now waits for native mouse release before returning the pointer.

In six alternating Linux source comparisons, median simulated dispatch with a 200 ms tool discovery delay fell from **220 to 16 ms**. With tools ready it changed from 16.64 to 16.31 ms. Startup was 975 versus 980 ms. Parallel reads of two already loaded museum pages fell from **117 to 59 ms** and **110 to 57 ms** in reverse order. Those reads exclude navigation, speech and model time. Windows laptop performance remains unmeasured. Maps returned no usable listings in four trials.

[Methods and limitations](https://github.com/Projectmonetspace/Jester/blob/v0.10.0/docs/PHASE-CHECKS.md) · [Raw local trials](https://github.com/Projectmonetspace/Jester/blob/v0.10.0/docs/data/integration-responsiveness.csv) · [Browser reads](https://github.com/Projectmonetspace/Jester/blob/v0.10.0/docs/data/phase3-browser-reads.csv) · [Reverse order](https://github.com/Projectmonetspace/Jester/blob/v0.10.0/docs/data/phase3-browser-reads-reverse.csv) · [All measurements](https://github.com/Projectmonetspace/Jester/tree/v0.10.0/docs/data)

## [0.9.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.9.0) (2026-12-28)

Enable Swarm and automatic Orchestrator research under **Tools → Parallel tasks**, then ask
“Compare admission prices at the Louvre and the Prado.” No command prefix is required.
A local check recognizes common multi-source research questions. Two or three browser workers
can read pages in parallel and return one comparison. You can stop individual workers or the whole group.
Paired Android controls the computer. The tabs share sign-ins. Extra model calls can cost more.
Automatic research starts off and requires 8 logical processors, 15.5 GiB usable RAM and 6 GiB available.
Pentium and Celeron machines keep single-task operation.

In two live museum comparisons, median times fell from **11.21 to 6.73 seconds** with named pages and
**11.12 to 8.32 seconds** with model planning. Five pairs per question on Linux with simulated hardware
eligibility, Chromium and DeepSeek. These tests used explicit commands and exclude speech and startup.
In six separate runs without a command prefix, Jester read both pages and returned both expected times every time. Median time was 8.08 seconds with named pages and 10.44 seconds with planning (three runs each).
After the manual Swarm parsing fix, all six repeat trials also passed. Medians were 9.29 seconds for named pages and 10.98 seconds for planned research. These unpaired trials show how much live timings can vary.
[Raw automatic routing runs](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/docs/data/automatic-2026-12-28.csv) · [Method and limits](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/docs/ORCHESTRATOR.md) · [Raw web results](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/docs/data/orchestrator-web-2026-12-28.csv) · [Raw local results](https://github.com/Projectmonetspace/Jester/blob/v0.9.0/docs/data/orchestrator-local-2026-12-28.csv)

## [0.8.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.8.0) (2026-12-27)

- Run a browser task while you work, or use Swarm for two independent web tasks on supported computers.
  Start and stop them by voice, from the desktop or from a paired Android phone.
  [Setup and recordings](docs/BACKGROUND.md#parallel-tasks) · [Live website timings](docs/SWARM-BENCHMARK.md).
- Minimize existing windows with a local command on Windows, macOS and Linux X11. Android can minimize the foreground app.

## [0.7.1](https://github.com/Projectmonetspace/Jester/releases/tag/v0.7.1) (2026-12-25)

A speed update, made with small Windows computers in mind. The numbers are from a Windows 10 laptop with 2 processors, 0.7.0 against the
new version, without the time the AI model takes.

- **The first action comes sooner:** after 1.3 seconds instead of 1.6 for the first task, and 0.7 instead of 0.8 for the next ones.
- **Less waiting between two actions:** 1.1 seconds instead of 1.2. Filling in a field and checking it takes 1.1 seconds instead of 2.0.
- **Windows: a slow window is no longer seen as empty.** When a window took longer than 0.8 seconds to answer, Jester saw only some of its
  buttons, or none. On that laptop this happened in 6 of 10 looks at a folder window; now it saw all 205 controls in 10 of 10.
- **The pill needs less than half the processor time** while Jester thinks and works.
- **Folders:** finding files by name is about 2.5 times as fast, and listing a folder with 1,000 files almost 10 times.
- **What it costs:** 7 to 10 MB more memory at most, and about half a second of work in the background once after each start.

What Jester may do, when it asks you, and what it hides or sends are the same as before. The Android app is the same as 0.7.0, apart from
its version number.

Measure it yourself: [bench/README.md](bench/README.md#using-the-computer-speed-without-a-model).

## [0.7.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.7.0) (2026-12-24)

Faster, more private, with a new look and a settings page for everything ([in pictures](docs/SETTINGS.md)).

- **One model does every step**, instead of a small one that clicks and a larger one that plans. In our own benchmark on simulated
  screens, 60 of 60 runs passed, in 4 seconds and for $0.0002 a task on average (0.6.2: 49 of 60, 5.5 s, $0.0003; the benchmark was
  corrected in a few places between the two).
- **Your device listens for "Jester" itself.** Up to 0.6.2, hands-free on the desktop sent every sentence to your speech model to look for the
  name. Now a small detector on your computer does that, and no sound leaves it before "Jester". The pill, the tray and the
  notification say when sound can go out and to whom. On Android the same detector is a download you can choose (55 MB).
- **Hands-free is your choice.** A new install starts with a key to hold, and setup asks. If you used Jester before, it stays on.
- **It shows "Listening…" while you still speak**, as soon as it hears its name, and gets the connection ready meanwhile.
- **Preset "Jester 0.5.0 (fast)"** on the Models page and in the phone's settings: exactly the models that version used, voice included.
- **Setup asks whether you also speak Hindi.** With *Yes* (44 MB, once), "ruko" and "ruk jao" are heard better.
- **To stop, say "ruko" or "stop", or press Esc twice.** "bas" works too, but about one in five is missed.
- **A new look**, the same on the desktop, the phone and in the browser: near-black, white and silver, with three silver balls as the
  icon. Each state has its own sign, motion and words; amber, green and red only mean "asks you", "done" and "error". It is always
  dark: the old light theme is gone, and `theme` in your config file does nothing. Your keys and other settings stay.
- **Settings for everything**, on their own pages: Behaviour, Appearance, Shortcuts, Privacy, Safety and Advanced, and more on Voice.
  Each has one line that explains it, a way back to the default, and a search over all of them. Changes wait for *Save*. New: your own
  instructions and rules per app, extra stop words and spellings of your wake word, microphone and speaker, where the pill sits and
  how big it is, *No limit*, start with the computer, a daily look for updates (off), and export and import without keys.
  `jester config list`, `get`, `set` and `reset` do the same in a terminal. The safety rules are shown there with a lock: nothing,
  your own instructions included, turns them off.
- **You have 10 seconds to answer an approval**, not 5, and 20 when there is a text to read. No answer still means no.
- **Test my voice** (setup → *Voice*) counts how many of your own "Jester" and stop words are heard. Nothing is sent or saved.
- **More buttons ask before they are pressed.** Of 184 risky buttons the old rules didn't know, 95 passed unless the AI model itself
  said they were risky; now 9 do. New: buttons that are only a picture ("🗑"), that programs call `ic_delete` or `btnPay`, and everyday
  words such as "Withdraw", "Close account" or "Deploy". A button without any name is looked at first, or you are asked.
- **Text that gives orders to AI assistants** is recognised in 13 languages, also with hidden or look-alike letters. Approval cards then
  warn you, and a web address you never named needs your OK.
- **Sensitive text is hidden before it goes to an AI model:** card and ID numbers, one-time codes, PINs, written passwords and keys, in
  the words and on the picture. *Settings → Privacy* turns it off. A filter, not a promise: see the README.
- **Memory, tasks, schedules, skills, logs and the command history are encrypted** with a key in your keychain or the Android Keystore.
  What you have is taken over at the first start. Before you go back to an older version, turn it off in *Settings → Privacy*.
- **Jester checks for itself.** It reads back what it typed and doesn't press Enter if the box shows something else. "Done" needs
  words on the screen that weren't there before; after a send, purchase or deletion it tells you when it couldn't confirm it.
- **Nothing you approved happens twice by accident.** An approved step is written down before it is done, so after a crash Jester knows
  it may have happened. If the same step comes up again, the card says you already approved it.
- **Spending limits hold with several tasks at once.** The most a call could cost is set aside before it is sent, for all tasks and
  programs together, and replaced by the real cost afterwards. Calls you stopped, replies that got lost and replies without a token
  count are no longer counted as free.
- **Your phone reaches your computer away from home**, if you turn it on (*Settings → Behaviour*). It goes through your own private
  network, such as Tailscale, or your own address; there is no Jester server ([how](docs/DEVICES.md#away-from-home)).
- **Word, Excel, PowerPoint and PDF files:** Jester makes them, reads them and changes them inside the folders you allow. It asks
  before it changes a file, and the old one stays in its bin for 30 days. Workbooks with charts, pivot tables, macros or pictures are
  read but not changed, because those would be lost; the words of an existing PDF can't be changed.
- **Background work in Windows programs:** "in the background, in Notepad, …" works in a program that is open, without your mouse,
  keyboard or the window in front ([what it can and can't do](docs/BACKGROUND.md#in-a-windows-program)).
- **Faster start of each task.** Speech, the models and the next task use one connection that stays open for a minute, and it is made
  while you are still talking or typing. `jester measure` shows how fast Jester starts on your computer and what it uses while it waits.
- **A busy model or a dropped connection** is tried again after 2, 5 and 10 seconds instead of ending the task. Stop, or your own mouse,
  now also ends a long text half-way.
- **Windows: text boxes with several lines are really cleared.** Many ignore Ctrl+A, so new text landed behind the old. If a box still
  shows the old text, Jester now notices.
- **A rare crash** at the start of a task is fixed.
- **Linux: clicks no longer get lost under the pill.** On Xfce, Jester's own window could swallow a click, so a text landed in the field
  before. Clicks go through now, and on every system that lists its fields Jester checks which one the text landed in.
- **Linux: apps made with GTK 4 work**, such as GNOME's Calculator. They report every button at the corner of the screen; Jester now
  works out where the window is.
- **Settings no longer keep memory** each time you open and close them (about 37 MB a time before).
- **Your own server without a key** works as soon as you name it, and counts as free.
- **Long links that delete or buy ask first**, in all seven languages.
- **Likely passwords and keys in a Linux terminal are hidden** in the text that goes to your model. A screenshot still shows them.

How well it hears you, and what goes where: [docs/PRIVACY.md](docs/PRIVACY.md).

### Known limits of hands-free in 0.7.0

- In recordings of real voices "Jester" was heard about 19 times in 20. Voices with an Indian accent were not in them: please use *Test my voice*.
- Ordinary talk woke it about twice an hour. That one sentence is then sent, and ignored.

### Also new

- Messages about missing parts show commands that install Jester. Before, they named a package on PyPI that belongs to another project.
- New guides: [settings](docs/SETTINGS.md), [common questions](docs/FAQ.md), [AI models](docs/MODELS.md), [using Jester](docs/USING.md),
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

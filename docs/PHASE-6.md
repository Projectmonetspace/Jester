# External agents

**From 0.14.** Codex, Claude Code, Cursor, OpenCode, OpenClaw and any other MCP client on this computer can use Jester as their eyes and hands. You connect each once.
After that one click gives access for a time. How it was tried, what it costs in time and what isn't checked: [V0.14.md](V0.14.md).
For 0.11 to 0.13, where you copied a configuration with a temporary key for each session, see [that version's page](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md).

## Connect a program

1. Open **Tools → External agents**. Jester looks for the programs it knows and shows a card for each.
2. Press **Connect**. The card says which file changes and what goes in. Nothing is written yet. Two ticks are off until you want them: one hour of access now, and a look at the window in front when it asks.
3. Press **Connect** again. Jester puts its one entry in, keeps everything else in that file, and keeps a private copy of the file as it was.
4. **What to do now** on the card lists what is left: close that program and open it again if it is open, then ask it “Use Jester's tool jester_info and tell me what it says.” **Copy the question** copies that. Jester never closes a program of yours. The list goes away by itself when it worked.

**Did you connect it with 0.13 or older?** The card says so and its button is **Replace old entry**. One click puts the right entry in the old one's place and gives access for an hour. You don't open or edit any file. What else stands there stays, and a private copy is kept. An old entry in a folder's own file (`.codex/config.toml` or `.mcp.json` in a project that Codex or Claude Code knows) is taken out too, because it counts before the other one in that folder. Until you click, the program itself can tell you what to do: the old entry answers it with that.

| Later | |
|---|---|
| **Renew access** | Access for 1 hour, or for as long as you set under Manage. Nothing to copy, nothing to restart |
| **Disconnect** | Ends access at once. The program keeps its entry |
| **Repair** | Shown if the entry is there twice, is switched off, or points at a Jester that moved. One click |
| **Manage → Remove** | Takes the entry out and deletes its key |
| **Stop everything now** | Ends access for all of them, stops what runs and throws away what waits |

Access also ends when its time is over and when Jester quits. Nothing but a click renews it.

**A program isn't listed?** Type its name below the cards and press **Add it**. You get a configuration to paste once. It holds no key. It has to run on this computer: one in a browser tab or in the cloud can't reach Jester.

**Is it really connected?** Under Manage are six lines: found, registered, Jester's connector answers, the program connected, it asked for the tools, it used one. Each says what was seen and when. Only the last one makes it *Verified*. **Check now** tries Jester's own side and, as far as it works without a model, the program itself. **Let … ask now**, for Claude Code, OpenCode and Cursor's command-line program, sends one real request on your plan there.

## Who thinks?

| | |
|---|---|
| **Direct Control** (from the start) | The connected program plans. Jester shows it the screen and does what it says. No model of yours is asked, and Jester needs no key |
| **Hybrid** | The same, and it may hand whole jobs to Jester's own models with `jester_task`. Those cost what your models cost |
| **Jester Agent** | The program hands over goals in words. Jester works them out with its own models |

## What may it see of your screen?

**Off** from the start. Each program has its own setting.

| | |
|---|---|
| **On demand** | A picture, or the list of buttons and fields, when it asks for one |
| **After every action** | Each action also answers with what the screen shows then, so the program needn't ask again |
| **Live view** | The same, and a program that can follow a live view hears when the screen changes. Jester finds out by itself whether it can. No other program is sent anything |

- It gets the list of controls where that is enough, and a picture only where it isn't or where it asks for one. A screen that hasn't changed isn't sent again.
- It sees the window in front. The whole screen is a tick of its own, and so are the errors a web page reports, and being shown each picture before it goes out.
- **Never shown:** Jester's own windows, password managers, online banking, and what you name under **Never show these**. Passwords and keys are masked where Jester recognises them. It can't recognise everything that is private.
- While a program may see your screen, a small bar on it names the program and has a Stop button. Nothing is looked at while nothing asks.
- What the program sees goes to the company whose model it uses. That is between you and that program.

- **Windows with administrator rights** (Task Manager, installers): Jester can show them, minimize them, bring them back and close them. Windows lets no ordinary program read, click or type there, and while such a window is in front Jester's mouse and keys reach nothing else either. The program is told so, and the step is yours. If you want Jester to work there, press **Restart as administrator** under **Manage**, below Full access. Windows asks you, and Jester comes back with these rights. Programs that Jester opens then have them too, and so has whatever a connected program does through it. Use it for that one job, then quit Jester and open it the usual way again. The button is there only if your own account is an administrator's.
- **After an update of Jester, close the connected program completely, open it again and start a new conversation.** Codex keeps the list of tools a conversation began with. `jester_info` tells the program to say so.

## The tools

| Tool | What it does, without a model |
|---|---|
| `jester_observe` | What is on the screen: the program in front, its controls with numbers, a picture |
| `jester_act` | Up to ten steps in one call: click, drag, scroll, type, keys, open a program. By number or by place in the picture, in pixels, or in thousandths with `places`. It stops at the first that fails |
| `jester_wait` | Waits until the screen changes or a text appears or goes |
| `jester_windows` | The open windows, without those left out |
| `jester_load` | Why the computer is slow: processor, memory, disk, battery, and the programs that use the most, measured for one second. Names of programs and numbers only, also of those in the background; not the ones you left out. Only for a program that may see your screen |
| `jester_page` | The web page in front, through [Jester's browser extension](SETUP.md): fields and links, text, tabs, or errors |
| `jester_calculate` | A sum; with `show_in`, typed into that calculator and read back from its display |
| `jester_open_app`, `jester_window`, `jester_close` | Open a program; minimize, maximize, restore or focus a window, or `show_desktop` to minimize all of them; close one |
| `jester_click`, `jester_type`, `jester_hotkey` | One control by its exact name, text, or keys, in one named program |
| `jester_browser` | Open an address, back, forward, reload, new tab |
| `jester_files` | One file operation in the folders you allowed |
| `jester_phone_observe`, `jester_phone_act` | The same on [your paired phone](#your-phone) |
| `jester_task` | Only in Hybrid and Jester Agent: anything in words |
| `jester_info`, `jester_tasks`, `jester_status`, `jester_cancel` | What the program may see and do now and how, and its own requests |

**You needn't explain the tools to the program.** Jester tells it at the start that it can see the screen and use the cursor. Say what you want done. If it still says that it can't see anything, look at the card: under **Manage**, sharing may be off.

**If a step without a model fails**, it fails and says so. Jester doesn't send the screen to a paid model instead.

## How often you are asked

Three buttons under Manage, for each program by itself. They don't depend on who thinks. No tool can change them.

| | What is asked | Ends |
|---|---|---|
| **Ask for approval** | One question per task. Your yes also covers the same kind of simple step in that program, and the answer | 10 minutes or 40 steps |
| **Approve for me** | Nothing for low-risk work. Jester asks when something is risky, private or leads out of the program | With its access |
| **Full access** | You allow it once, for the kinds of work and, if you name them, the programs you choose. Then nothing for ordinary work | After 15, 30 or 60 minutes |

**In every mode you are asked about**, once each, where it happens:

- deleting or replacing a file, closing a window or tab, keys that leave or close the program
- sending, paying, buying, calling, and everything else Jester's safety rules ask about in your own tasks
- commands in a terminal, programs for passwords or money, addresses in your own network or that carry a lot of data
- handing over an answer that may be private: what is in your files, mail or messages, and anything that looks like a key. With *Full access* you can tick this too; keys are still hidden

Passwords, PINs and card numbers are never typed, and blocked apps stay blocked. What decides are fixed words, program names and where an answer came from ([the list](../spec/agents.json)), never a model. So it can ask once too often, and it can't know that a harmless-looking answer is private to you.

**Programs ask too.** Codex and Claude Code have questions of their own for every tool. Jester's entry for Codex switches those off for Jester's tools only, so you aren't asked twice; the card says so before it writes. In the others, choose “always allow” for Jester if they ask too often. Questions of Windows itself, such as for administrator rights, are never answered by Jester.

## Several requests

Each has its own number. One has the mouse and the keyboard; the others wait their turn, up to ten minutes, and the answer says at which place. Sums and files are done beside it, as many at once as the computer takes: one on a Pentium or a busy computer, up to four on a strong one. A program can have eight requests open. None can see or stop another's.

## Your phone

Pair it under **Tools → Phone**, then choose it under Manage. The phone decides: it asks you on its own screen, for 15 minutes or an hour, and asks again for what leaves a mark. A bar with Stop stays on it. Touch the phone, and the program waits. Jester itself, password and bank apps and blocked apps aren't shown. No model is asked on either device.

## When something is wrong

Manage → **Advanced** has the entry as text, the copies of the file before each change, and a repair that also makes a new key.

| The card says | What to do |
|---|---|
| The program hasn't connected yet | It hasn't read its configuration. Start it again as the card says |
| Its configuration can't be read, is open elsewhere, or is read-only | Nothing was changed. Put that right and press **Try again** |
| Something else there is already named “jester” | Jester leaves it alone and registers as `jester-desktop` |
| Jester isn't running, or access is off | The program is told so in a sentence. Open Jester or press **Renew access**, then ask it again. No restart |

- **Updates.** The entry names a place in Jester's own folder that always leads to the Jester you use, also when you move a portable copy and start it once from its new place. **On Windows an update ends the connector** that open programs are using, because files in use can't be replaced there. Start those programs again afterwards, or reconnect Jester in them (`/mcp` in Claude Code).
- **Uninstalling** on Windows takes the entries out first. A portable copy, a Mac and a Linux package can't do that by themselves: press **Remove** first, or run `jester agents remove --all`.
- `jester agents list` shows what is registered.

**When the program itself is stuck**, it can read [a guide written for it](../spec/agent-guide.md): how to do things, what an answer means, what it can't do. Jester gives it the address and the text, so it needs no web search of its own.

**Something doesn't work?** Press **Report a problem** at the end of Tools → External agents, or let the program write the report. Jester shows you the text first. Nothing is sent: you can change it, and only your click opens GitHub's form with it, where you submit it yourself. GitHub shows reports to everybody, so leave out what is private.

## One big task, recorded

Claude Code got one request and could use nothing but Jester:

> Use Jester to make me a small report about the five tallest buildings in the world. Look up their heights on Wikipedia in the browser. Put the names and heights into a LibreOffice Calc sheet, add the average with a formula and a bar chart, and save it as tallest.ods in Documents. Then write a three-sentence summary in the text editor Mousepad and save it as summary.txt in Documents.

**[The whole recording](images/jester-claude-code.mp4)** (3 minutes 27 seconds, 4 MB) is one piece at real speed, without cuts. Wikipedia refused the first try (“too many requests”), and Claude Code loaded the page again. Both files were opened and checked afterwards: the five heights are those on the page, the averages are formulas (667.8 m and 2,191 ft), the chart shows column B.

Claude Code 2.1.358 with `deepseek/deepseek-v4.1-flash-1214` through OpenRouter, Linux, Direct Control, Full access, a new user with nothing of anybody's in it. Jester asked nothing during the task, because nothing was sent, deleted or paid.

Every try of this task, in order:

| Try | Result | Time | Calls of Jester | Cost |
| --- | --- | --- | --- | --- |
| 1 | stopped: Jester took Enter in the sheet for sending and asked | | | |
| 2 | stopped: Jester took the Format menu for formatting a disk and asked | | | |
| 3 | done | 157 s | 38 | $0.004 |
| 4 | stopped: a height of 599.1 arrived as 59.1, and the screen went black for seconds | | | |
| 5 | done; the chart lay over the average | 250 s | 49 | $0.008 |
| 6 | done; this is the recording | 198 s | 59 | $0.016 |

What stopped tries 1, 2 and 4 were faults of Jester, and 0.14.4 has them fixed. Six tries with one model on one computer say that it can be done, not how often it works for you. [bench/record_agent.py](../bench/record_agent.py) makes such a recording.

## What protects it

- The entry holds no key. Each program has its own, made by Jester and kept in the system's keychain, or in a file only your user can read if there is no keychain. Jester says which.
- Jester and its connector prove that key to each other with fresh numbers before anything else is said. Jester's address is new at each start. There is no network port.
- **The limit:** another program that runs as you could read that key, or press Jester's buttons, as it could do anything else you can. Jester shows the name and process that really connected, and says if a program calls itself something else than expected. Use this on a computer you trust.

## Standalone server

Run `jester mcp-stdio` from an MCP client using a private child process with piped stdin and stdout. It only exposes `jester_info` by default. No network endpoint starts. This standalone mode runs independently of the optional desktop session.

Use `jester mcp-stdio --allow-window-requests` for a dedicated local session. The process takes the schedules lock, so exit the existing resident app first. The trust boundary is access to the inherited process pipes and local user confirmation. Jester checks the direct parent process for window sessions. See the limits below. Do not bridge the pipes to a network, add it as a service or share a process among clients. The schedule lock does not exclude all possible standalone automation processes.

| Tool | Scope |
|---|---|
| jester_info | This session's capabilities. No screen, window list or file data |
| jester_minimize | One named existing app. Choose chrome, firefox, explorer, notepad or chatgpt. Availability varies by OS |
| jester_status | State of the current opaque ticket only |
| jester_cancel | Cancel a pending confirmation. An action already sent to the OS cannot be undone |

Only the person at the computer can grant a request in the local dialog. The default is No. Requests expire after 30 seconds. Show Me and blocked apps remain enforced when dispatching. Only one outstanding request is allowed. Closing the pipes revokes pending work. The backend never plans, types or sends content, so no model cost is incurred. No general task, write or observation interface has been enabled. Start without the flag or close the process to disable.

## Test record

40050c5, Linux, Python 3.12.14, Qt offscreen. 38 MCP client/server checks passed. [Ten cold process trials](data/phase6-inbound.csv) with the repository's stdio MCP client. Run `python bench/inbound.py --out trial.csv`. Alternating order, no discarded warmups, five per configuration. Median connect (including process launch) was 190.60 ms for metadata and 518.62 ms with dialogs enabled. Median info round trips were 0.256 and 0.184 ms respectively. All five submitted requests were cancelled, median cancellation 15.17 ms and p95 22.52 ms. No approvals granted in that benchmark. Unit tests exercise deny, duplicate, revoke, foreign ticket and invalid argument handling. The first run used only the built-in client.

### Independent client

[All six trials](data/phase6-sdk.csv) connected with the official MCP Python SDK 1.30.0 using protocol 2025-11-25 at 1dd3d48. With the SDK installed for the test client only, use `python bench/inbound_sdk.py --out trial.csv`. Timed from cold process creation through tool discovery. Median 176.85 ms for metadata and 769.17 ms with local dialogs. The full test suite was active. The three restricted sessions refused window requests. The other three refused an unknown app, accepted a pending Chrome request, cancelled it and confirmed its cancelled state. No window action was authorized.

### Direct launcher checks

From 08827ba, window-enabled sessions require a readable direct parent executable. Jester compares its process ID, resolved image path and file identity at startup, before showing the dialog and before acting. The local dialog displays the launcher's name and process ID, with the path under Details. No command line, executable path or screen data is sent to the caller. If the operating system blocks inspection, window requests stay unavailable. Metadata-only mode needs no launcher check by default.

To require a specific executable for one session, include `--require-launcher /absolute/path/to/program` in the server arguments. Use the executable that starts the process directly. A wrapper, Python or Node can run many different scripts. This check identifies a launcher, not a script author, package signature, account or every reader of an inherited pipe. An argument chosen by the caller cannot impose a machine-wide policy. Keep the local confirmation and private pipes.

Linux Xvfb, Python 3.12.14. 57 focused MCP and launcher tests passed, including matching and missing paths, replaced images, teardown, denial and cancellation. [Six more SDK trials](data/phase6-launcher-sdk.csv) with the previous SDK method all passed. Median connect time was 521.66 ms for metadata and 1,127.38 ms with dialogs. Android compilation ran concurrently. These timings cannot isolate the overhead of launcher checks. No physical permission was granted. Native Windows and macOS image lookup still need real platform testing. Disable window mode to return to metadata-only operation.

### Idle sessions

[Eight idle sessions](data/phase6-idle.csv) at 0e1ea21. Run `python bench/inbound_idle.py --out idle.csv` on Linux. Each child required its real Python parent executable and used a disposable profile. Four alternating pairs, 0.5 s settling after a capability query, then five seconds without requests, followed by the same query. All eight responded correctly. No approval appeared. No models ran. The Android build and a voice benchmark were active elsewhere on the two-core worker.

The metadata-only sessions ended at median 19.04 MiB of private memory. The four sessions with the approval UI available ended at 59.83 MiB. Linux reported zero CPU ticks across the four metadata intervals and one across the four UI intervals, about 0.05% of one core for UI. A tick was 10 ms. Zero observed ticks cannot establish zero CPU use. These processes exist only when an external client starts them. The resident app does not launch a server.

## Other names for a key

The key driver takes `mod`, `primary` and `cmdorctrl` for Ctrl (Cmd on a Mac) and `windows` for Cmd. The safety gate knew none of them. In a simulated Outlook a model's `ctrl+enter` got the question before sending and `mod+enter` was pressed without it. The gates of v0.1.0, v0.5.0, v0.8.0, v0.9.0, v0.10.0 and v0.11.0, run again on 2026-12-31, all let `mod+enter` through in a mail app where `ctrl+enter` asks. 5d7a0e7 makes the gate read every name as the driver does, in both cores, and a test compares the two for every name the driver knows.

## Native app workflow

In an app exposing accessibility tabs, “Click the Editor tab” and “Switch to the View tab” can run locally. A single exact name, enabled tab and unchanged foreground window are required. Jester uses the existing safety gate, clicks at most once and checks the selection. If the app does not expose selected state the result can be unverified even if the tab changed. If no tab matches, normal planning is still possible. This shortcut works without an MCP client too.

[Raw Mousepad trials](data/mousepad-mcp.csv). Run with [resident_mcp.py](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/bench/resident_mcp.py) of 0.13.0 on Linux with the SDK, Xvfb, Openbox, D-Bus and Mousepad installed. Each independent trial used a disposable home and isolated display. A client cancelled the first launch, opened Text Editor Settings once, inspected the actual Mousepad controls, selected Editor then View, checked that the displayed settings changed and came back, and decoded a reviewed screenshot. Real app, OS clicks and accessibility. Dialog responses were simulated. The scripted offline planner selected exact live tab IDs if needed. No paid provider, no saving preferences or private screen data.

All nine runs passed. Runs 1–3 were development pilots with concurrent Android work. The revision field records the checkout. Run 1 included uncommitted search and benchmark changes and run 3 included the initial uncommitted tab shortcut. Runs 4–9 used desktop 5b7859b with core a683a64 (baseline) or 5b7859b (candidate), alternating AB, BA, AB. The imported loop module's source directory was checked for each. Six tab changes per version, nine scripted calls before and zero after. Median tab request to final status including approval and review was 2,757.47 ms before and 2,764.36 ms after. No overall speedup with an instant planner. Do not infer physical voice or live model timings. Opening a local MCP session is optional, and MCP tasks still require consent.

## Paired stop during delivery

18aa2fd fixes a stop race for regular paired tasks, in both directions. A task in the sender's retry queue may already be running. Removing the retry used to suppress the stop message. Both clients now remove the retry and send a separate stop for that task ID. A stop can be retained for 600 seconds. Loss of connectivity can still delay or prevent a stop and an action already dispatched may finish. This does not add offline queuing to the separate external-agent consent path.

The initial desktop suite caught a missing stop. With the receipt acknowledgement deliberately withheld, the same missing message reproduced against the old sender in desktop/tests/test_together.py. After the fix the delayed-acknowledgement case passed among 117 Linux tests covering the paired link, UI navigation, theme and task controls. Android app debug unit suite on 2026-12-30 UTC passed 60/60 with no skips. TogetherTest.stopAfterDeliveryBeforeAcknowledgement used Robolectric with the Python peer_server.py and took 0.974 s including pairing. This time is a test duration. No physical Android, microphone, network-loss latency or release-package claim.

## Evidence from earlier versions

Trials of 0.11 to 0.13, with the session key you copied each time: [clients, sessions, the key, a task from an agent's own model](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#resident-integration-evidence), [direct tools on Windows and Linux](V0.13.md).
Their scripts are in [that version](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/bench).

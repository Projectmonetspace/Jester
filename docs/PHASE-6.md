# External agents on the development branch

**v0.10.0** has the separate [command-line server](#standalone-server) below. Tools → Connections lets Jester call other MCP servers. The following desktop page is included in 0.11.0 and later.

1. Open **Tools → External agents**, or use Settings → External agents or the tray shortcut. Start a session in Act mode. Leave preview sharing unchecked unless you need it.
2. Select the local client. Use **Copy configuration** to include the temporary key hidden in the preview. Paste the generated entry into its private configuration and reconnect. Keep the address private. Never paste it into a project, commit or forward it over the network. Test connection checks the local relay when no client is connected.
3. Tell the client what you want done. It picks one of the tools below. The answer of a single step is its result, and `jester_status` waits up to 20 s at a time for the end of a longer one.
4. Status includes steps, model calls and cost on completion, and `measured`: how long it waited, worked and was asked, and which questions there were. If the price of a call isn't known, the cost is that of the others and `calls_without_a_price` counts the rest. Tasks that need a model use your normal models and spending controls. These models may receive screen contents and cost money, even with preview sharing off.
5. Optional `jester_inspect` and `jester_screenshot` require separate permission to capture and then share the exact preview. The image is returned once, with the status. Review carefully. A monitor can include unrelated windows. Masking can miss sensitive content, particularly without accessibility data. Configured blocked apps disable previews entirely. The screenshot setting “never” blocks images. Turning off accessibility blocks control labels.
6. Closing Tools keeps the session open. Disconnect, quit or let the one-hour timer expire to revoke access. Reconnecting after revocation requires a fresh configuration. Stopping cannot undo actions already sent.

### The tools

New on the development branch, not in 0.12.2.

| Tool | What it does, without a model |
|---|---|
| `jester_calculate` | A sum; with `show_in`, typed into that calculator program and read back from its display. A sum alone is never asked about |
| `jester_open_app` | Opens a program or brings it to the front |
| `jester_window` | Minimize, maximize, restore or focus a window |
| `jester_close` | Close a window. Asked every time |
| `jester_click`, `jester_type`, `jester_hotkey` | One control by its exact name, text, or keys, in one named program |
| `jester_browser` | Open an address, go back or forward, reload, new tab |
| `jester_files` | One file operation in the folders you allowed in Jester |
| `jester_task` | Anything in words. What is exactly one of the above needs no model either. `background` does research in a tab of its own |
| `jester_tasks`, `jester_status`, `jester_cancel` | This program's own requests, by number |
| `jester_start`, `jester_finish` | Only in *Ask for approval*, and never needed: one question for a job in several programs |

Every tool says whether it only reads, can destroy something or reaches the internet, so that a program such as Codex can tell them apart. Jester also tells the program once, when it connects, to use the single steps when it knows what to do.

**If a step without a model fails**, for example because something else came to the front, it fails and says so. Jester doesn't send the screen to a paid model instead. The program can ask for that with `use_model`, and then it counts as a task for your models.

### How often you are asked

Three buttons at the top of **Tools → External agents**. They hold for everything a program sends: words, single steps, background work, and handing back the answer. No tool can change them.

| | What is asked | Ends |
|---|---|---|
| **Ask for approval** | One question per task. Your yes also covers the same kind of simple step in that program, and the answer | 10 minutes or 40 steps |
| **Approve for me** | Nothing for low-risk work. Jester asks when something is risky, private or leads out of the program | With the session |
| **Full access** | You allow it once, for the kinds of work and programs you leave ticked. Then nothing for ordinary work | After 15, 30 or 60 minutes |

The window shows what is allowed now and how long it still holds. **Revoke access** ends it at once. **Stop everything now**, there and in the tray menu, also stops what is running and throws away what waits. A new session, quitting and the end of the hour go back to *Ask for approval*.

**In every mode you are asked about**, once each, where it happens:

- deleting or replacing a file, closing a window or tab, keys that leave or close the program
- sending, paying, buying, calling, and everything else Jester's safety rules ask about in your own tasks
- commands in a terminal, programs for passwords or money, addresses in your own network or that carry a lot of data
- handing over an answer that may be private: what is in your files, mail or messages, and anything that looks like a key. With *Full access* you can tick this too; keys are still hidden
- screenshots and control names, which also need their own tick

Passwords, PINs and card numbers are never typed, and blocked apps stay blocked. What decides are fixed words, program names and where an answer came from ([the list](../spec/agents.json)), never a model. So it can ask once too often, and it can't know that a harmless-looking answer is private to you.

**Programs ask too.** Codex and Claude Code have questions of their own for every tool. The configuration for Codex and the start command for Claude Code switch those off for Jester's tools only, so you aren't asked twice; the page says how to keep them. Questions of Windows itself, such as for administrator rights, are never answered by Jester.

### Several requests

Each has its own number. One has the mouse and the keyboard; the others wait their turn, up to ten minutes, and the answer says at which place. Sums and files are done beside it, as many at once as the computer takes: one on a Pentium or a busy computer, up to four on a strong one. A program can have eight requests open, and four programs can be connected. None can see or stop another's. *Full access* holds for all programs of the session. Nothing looks for work while nothing waits.

Only use on a trusted computer. The MCP relay starts no network listener. Optional phone pairing uses the existing device link. The relay and desktop check a session key using fresh challenges before exchanging requests. The generated entry supplies it through the relay environment. Protect the clipboard, client configuration and process environment. A selected client name changes the example configuration only. It does not authenticate the calling application. Another program with access under your user account could submit requests. Deny unexpected prompts. The local confirmation dialog defaults to No and expires in 60 seconds. A program capable of controlling the same desktop could operate dialogs. There is no verified protection against that threat. So *Full access* is for programs whose work you would also let happen while you look away.

[What it does to speed, and how it was measured](V0.13.md).

## Resident integration evidence

Linux source checkout, temporary profiles, no paid model calls. At f0b55ba, 135 focused tests passed. [Codex CLI app-server](data/codex-mcp.csv) discovered all four default tools of that version, read capabilities and cancelled a pending request in 3/3 runs. Median cold discovery 1,608 ms, median cancellation 10.625 ms. Earlier development runs sometimes listed zero tools with a single connection. Codex opens multiple connections. Run `python bench/codex_mcp.py --out trial.csv` with Codex installed. This tests the client protocol with a stub runner and no model turn.

The official MCP Python SDK 1.30.0 cancelled a pending request then ran “Open XTerm” through the desktop session on disposable Linux Xvfb with Openbox. Each trial opened one real window with zero model calls. [Initial run](data/resident-mcp-1.csv), [preview run](data/resident-mcp-2.csv), [multi-connection revision](data/resident-mcp-3.csv). Last run measured 735 ms for cold connection, 3,120 ms for the task and 1,823 ms for a reviewed screenshot. The benchmark simulated local dialog decisions and included the approval delays and polling. These single trials do not establish a speed change. Run `python bench/resident_mcp.py --out trial.csv` on a disposable test host with XTerm, Xvfb, Openbox and the SDK installed.

Claude Code and OpenCode have since passed [discovery](#claude-code-and-opencode-discovery). [Cursor and OpenClaw](#cursor-and-openclaw) followed. Packaged Windows and Mac paths, physical approvals, workflows with clicks and physical Android remain open.

## Paired Android tasks

From 69476a8, use matching desktop and Android builds. Pair under **Tools → Phone** and leave exactly one paired phone connected. In **Tools → External agents**, check **Allow requests on one connected Android phone** before starting a new session. The session stays bound to that phone. Leave the option off to omit the Android tool.

1. Unlock the phone, enable the Jester accessibility service, use Act mode on both devices and open Jester on Android. Keep both devices idle.
2. The local client requests `jester_android_task` with a single `task` string. Review the task and selected phone on the desktop. Only after approval does Jester send the text to the phone.
3. Review the request on the phone's home screen or **Your computer** and tap **Run on this phone** within a minute. The phone waits for live confirmation from the computer. A busy, locked or older phone cannot run this request via the ordinary handoff queue.
4. Use the same connection to poll `jester_status`. The stages include contacting, awaiting_phone_approval, starting and running. The phone uses its configured models, permissions and budget. Additional prompts stay on the phone. Its summary returns to Jester on the desktop for review before the external client can read it. The phone has no direct screenshot or inspect tool here.
5. Cancel with `jester_cancel`, stop on the phone or disconnect. There is no automatic retry. Loss of the final phone report leaves steps, usage and cost unknown. Check the phone before retrying. Closing the connection cannot reverse a completed action.

External tasks skip personal memory recall, saved skills, resumable task storage and step logs. Provider data policies, normal billing records, visible app history and any actions actually taken still apply.

**Validation.** Linux Xvfb, Python 3.12, JDK 21, debug Robolectric with the Python peer. 130 desktop checks and 59 Android app tests passed without skips. [All 21 pairing test durations](data/paired-agent-checks.csv) are JUnit case times including setup, not task latency. The first Android attempt could not resolve a Robolectric SDK. With both SDK jars available, the first 19 cases passed before adding two tests. The desktop run initially had three missing display failures, five skips and a test double without a HUD state. Fixed the fixture and used Xvfb for the clean rerun.

`TogetherTest.residentMcpClientToPhoneAndBack` exercises the stdio relay, resident desktop, encrypted peer, simulated taps, one scripted phone model response and reviewed summary. No paid calls. Other cases cover denial, expiry after consent, stopping during a question and late starts. Desktop peer tests cover invalid and missing usage and revocation. Reproduce with `python -m pytest desktop/tests/{test_mobile_agent_link,test_together,test_agent_link,test_tools_window,test_desktop}.py` on a test display and `JESTER_PEER_SERVER="/absolute/path/to/python /absolute/path/to/desktop/tests/peer_server.py" ./gradlew :app:testDebugUnitTest` from android. Check the skipped count. No physical phone or live app workflow was tested here.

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

## Native app workflow

Use Tools → External agents with preview permission. On the desktop, in an app exposing accessibility tabs, “Click the Editor tab” and “Switch to the View tab” can run locally. A single exact name, enabled tab and unchanged foreground window are required. Jester uses the existing safety gate, clicks at most once and checks the selection. If the app does not expose selected state the result can be unverified even if the tab changed. If no tab matches, normal planning is still possible. This shortcut works without an MCP client too.

[Raw Mousepad trials](data/mousepad-mcp.csv). Run `python bench/resident_mcp.py --mousepad --out trial.csv` on Linux with the SDK, Xvfb, Openbox, D-Bus and Mousepad installed. Each independent trial used a disposable home and isolated display. A client cancelled the first launch, opened Text Editor Settings once, inspected the actual Mousepad controls, selected Editor then View, checked that the displayed settings changed and came back, and decoded a reviewed screenshot. Real app, OS clicks and accessibility. Dialog responses were simulated. The scripted offline planner selected exact live tab IDs if needed. No paid provider, no saving preferences or private screen data.

All nine runs passed. Runs 1–3 were development pilots with concurrent Android work. The revision field records the checkout. Run 1 included uncommitted search and benchmark changes and run 3 included the initial uncommitted tab shortcut. Runs 4–9 used desktop 5b7859b with core a683a64 (baseline) or 5b7859b (candidate), alternating AB, BA, AB. The imported loop module's source directory was checked for each. Six tab changes per version, nine scripted calls before and zero after. Median tab request to final status including approval and review was 2,757.47 ms before and 2,764.36 ms after. No overall speedup with an instant planner. Do not infer physical voice or live model timings. Opening a local MCP session is optional, and MCP tasks still require consent.

## Linux packaged relay check

b2bffcf extends selftest to navigate Settings → External agents, start access, exercise the command-line MCP relay using jester_info and verify disconnect and configuration removal. A source smoke passed. On 2026-12-30 UTC a Linux x86-64 PyInstaller 6.22.3 build from 7faa56a passed both Jester and jester-cli selftests under Xvfb. Both reported “the app: starts, with its tray menu, windows and MCP relay”. The test used ephemeral homes, a supplemental CA file from this workspace's Python runtime and a host PortAudio library path. This is a development check with host dependencies, no distribution artifact. Windows and macOS packaging and client-specific interoperability remain open.

## Paired stop during delivery

18aa2fd fixes a stop race for regular paired tasks, in both directions. A task in the sender's retry queue may already be running. Removing the retry used to suppress the stop message. Both clients now remove the retry and send a separate stop for that task ID. A stop can be retained for 600 seconds. Loss of connectivity can still delay or prevent a stop and an action already dispatched may finish. This does not add offline queuing to the separate external-agent consent path.

The initial desktop suite caught a missing stop. With the receipt acknowledgement deliberately withheld, the same missing message reproduced against the old sender in desktop/tests/test_together.py. After the fix the delayed-acknowledgement case passed among 117 Linux tests covering the paired link, UI navigation, theme and task controls. Android app debug unit suite on 2026-12-30 UTC passed 60/60 with no skips. TogetherTest.stopAfterDeliveryBeforeAcknowledgement used Robolectric with the Python peer_server.py and took 0.974 s including pairing. This time is a test duration. No physical Android, microphone, network-loss latency or release-package claim.

## Claude Code and OpenCode discovery

At f89f0f9 on Linux, Claude Code 2.1.358 and OpenCode 1.19.6 each initialized the resident MCP session, requested the tools and received four entries in all three runs. [Raw CLI and protocol results](data/mcp-clients.csv). Median wall time for a fresh `mcp list` process was 956 ms and 4,015 ms respectively with the Python test suite running. Time includes client startup and checking server health. No model inference, API keys or task calls. This verifies discovery and configuration, not task execution or approval handling by either client.

With both CLIs on PATH, run `python bench/mcp_clients.py --out fresh.csv`. Each run uses isolated temporary profiles and a new local session with preview and Android off. The only trusted test folder is an empty temporary working directory. The benchmark counts methods and tool entries at the server. Client output can contain the session address and is never saved.

**In the app**: Tools → External agents lists these steps for the program you choose. For Claude Code and OpenCode, **Copy start command** saves the configuration as a private file in Jester's own folder (`external-agents`) and copies a command that starts the program with it: `claude --mcp-config <file>`, or `opencode` with `OPENCODE_CONFIG` set to the file. The program's own settings aren't touched. Jester deletes the file when the session ends, when you quit, or at the next session after a crash. Tried on 2027-01-01 on Linux without a model call: Claude Code listed Jester as connected with its four tools, OpenCode as connected, and the file was gone afterwards. The commands for PowerShell are only tested as text, not on Windows.

- **Claude Code**. Use the user scope of the CLI's MCP configuration. With Jester's session enabled, open a trusted working directory and run `claude mcp list`. Current Claude Code can skip local servers in untrusted folders.
- **Claude Code, without changing its settings**. Save what **Copy configuration** gives you as a file outside your projects, such as `jester-mcp.json` in your home folder, and start `claude --mcp-config` with that file's path. `/mcp` then shows jester with 4 tools. For a new session, copy again, replace the file and start Claude Code again. Tried on Linux with Claude Code 2.1.358 and a pretend model: two sessions one after the other connected and called `jester_info`. Not tried on Windows or a Mac.
- **OpenCode**. Merge the generated mcp entry in the private user config. The Linux run used `~/.config/opencode/opencode.json`. Run `opencode mcp list`.
- Disconnect the session and remove or replace the temporary entry when finished. Never commit the entry.

## The session key, tested

v0.11.0 went out with the key check of 14d5ef0 untested. At 2ccbb79 and 72b5a3d it is tested, with the real relay as a client starts it and with raw sockets:

| Case | What happens |
|---|---|
| Key missing, too short or malformed | The relay stops before it connects, exit code 2, and says to copy a fresh configuration |
| Wrong key, or the key of an ended session | Refused, exit code 1, nothing is answered and no session starts |
| Anything sent before the proof, a recorded proof, Jester's own proof sent back | The connection is closed |
| Never proves it | Closed after five seconds |
| Four programs without the key | They have places of their own and never take a client's |
| A client goes in the middle of proving it | Its place is free again |

The key is not in the command line, in what the relay prints or in the window's preview. Tests check each.

Changed on the way:

- **The hour is by the clock.** The timer stood still while a computer slept, so a session could outlive its hour. It now ends at the first contact after that, and an approval given after it starts nothing.
- **The clipboard.** The copied configuration is marked so that Windows' clipboard history and cloud clipboard and KDE's Klipper don't keep it, and it leaves the clipboard when the session ends, unless you copied something else since. The Windows marks were not checked on a real Windows clipboard history. Mac clipboard managers get no mark: Qt can't write the one they look for.
- **Clear refusals.** The relay says on stderr why it was refused. It used to say nothing about a wrong key.
- **A crash** when the session object went right after it dropped a client (72b5a3d). The app keeps that object until it exits, so this showed only in the test suite.

The same clients again after the change, no model calls: Claude Code 2.1.358 and OpenCode 1.19.6 [3/3 each](data/agent-auth-clients.csv), Codex CLI 0.180.0 [3/3 with a cancelled request](data/agent-auth-codex.csv), the official Python SDK 1.30.0 [once, with a real XTerm window and a reviewed screenshot](data/agent-auth-sdk.csv). Linux only, approvals pressed by the script. The earlier trials above predate the key.

Still open: the packaged Windows and Mac apps with a real client, and a program that controls the same desktop, which could press the approval itself.

## Other names for a key

The key driver takes `mod`, `primary` and `cmdorctrl` for Ctrl (Cmd on a Mac) and `windows` for Cmd. The safety gate knew none of them. In a simulated Outlook a model's `ctrl+enter` got the question before sending and `mod+enter` was pressed without it. The gates of v0.1.0, v0.5.0, v0.8.0, v0.9.0, v0.10.0 and v0.11.0, run again on 2026-12-31, all let `mod+enter` through in a mail app where `ctrl+enter` asks. 5d7a0e7 makes the gate read every name as the driver does, in both cores, and a test compares the two for every name the driver knows.

## A task from an agent's own model

After 0.12.0, on Linux: OpenCode 1.19.6 with its own model (DeepSeek V4.1 Flash through OpenRouter) was told in plain words to have Jester fill in a guest book in Chromium and save it. Jester did it with its default model. A script answered the three questions Jester asks at the computer (run it, save the entry, share the result). [Six rounds](data/tune-agent-task.csv), each on a fresh page: the page got the right name and city, once, in all six, for well under a cent.

**Saved more than once.** An earlier run of three didn't load the page again between rounds. In its third round, on a page that already showed "Saved for Ada", Jester saved four times. On a fresh page that never happened (24 of 24 rounds with one save). But a page that shows nothing new after a save is a real case, and there were two faults. Jester told its model that nothing had happened and to do what was missing. And when the model called the same button harmless the second time, Jester pressed it without asking. Now the model is told that the step was approved and may have worked, and what you approved once in a task is always asked about again. On such a page 4 of 9 rounds saved more than once before, 3 of 29 now ([raw](data/tune-save-once.csv)); the card for a second save says that you approved it already. The test script always said yes. The phone has the same change, tested without a real model.

**Asking is now waiting.** Until now `jester_status` answered at once, so an agent had to guess how long to sleep; in a first trial the task was done after 11 s and the agent asked again after 65. Now the answer comes when the task is over, or after 20 s if it isn't yet. The agent needs two questions instead of up to six. Other messages, a cancel too, go on meanwhile, and an agent that leaves still ends its task.

The rounds took 64 to 69 s in all, most of it in OpenCode here: it holds a finished answer for about a minute before it goes on, and did the same with a plain shell command without Jester. In two of the six that pause came before it asked for the result, which is why they say 57 and 58 s until the answer, and the others 5 to 7. The cause wasn't looked for.

`python bench/agent_task.py --out new.csv` repeats it. Not checked: the models inside Cursor and OpenClaw, Windows, a Mac.

## Cursor and OpenClaw

On 2026-12-31 on Linux, with no account and no model call, [three runs each](data/mcp-clients-openclaw-cursor.csv): OpenClaw 2026.9.2 (`openclaw mcp probe jester`) and the Cursor CLI 2026.12.29 (`cursor-agent mcp list-tools jester`) opened a Jester session with the configuration that **Copy configuration** gives, and listed its four tools. Median 1,902 and 1,237 ms with the client's own start.

This found a mistake: Jester's configuration for OpenClaw had the name `mcpServers`, which OpenClaw refuses as invalid. It now uses OpenClaw's own `mcp.servers`; the version in 0.11.0 and 0.11.1 doesn't work there.

- **OpenClaw**. Merge the entry into `~/.openclaw/openclaw.json`, then `openclaw mcp probe jester`.
- **Cursor**. Merge it into `~/.cursor/mcp.json`. The CLI asks you to approve a new server once, or `cursor-agent mcp enable jester`.

To repeat it: `python bench/mcp_clients.py --clients OpenClaw Cursor --out new.csv` with both programs installed. Not checked: a task started by their models, which needs their accounts, and the Cursor editor's window.

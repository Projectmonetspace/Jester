# Find the 0.14.2 controls and follow 1.0 development

The **v0.10.0** installer has **Tools → Connections**. It lets Jester call another MCP server. The **External agents** setup for letting a local MCP client call the running Jester is in **0.11.0** and later. The separate v0.10.0 command-line server has [limited controls](PHASE-6.md#standalone-server).

## Run this checkout

Quit any older tray instance. From the root of this development checkout or extracted source archive, use Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked --all-packages
uv run --locked jester app
```

This starts the desktop app and can use your existing Jester profile. Use a test OS account to isolate settings. Keep API keys and session configuration private. Android needs its own matching app build. This source tree is a work in progress. [Delivery register](ROADMAP-1.0.md) tracks remaining checks.

### Launch directly into Tools on Windows, macOS or Linux

Quit the installed version in the tray first. From the extracted development source folder, use one of these commands. The same commands work in PowerShell. The first run may install dependencies from the lockfile. Jester uses your ordinary desktop profile and OS keychain. Use an isolated test OS account if you want to keep settings separate.

To inspect inbound MCP permissions, run

```sh
uv run --locked --all-packages jester app --open-tools external-agents
```

To check hardware eligibility and research controls, run

```sh
uv run --locked --all-packages jester app --open-tools parallel
```

If Jester needs initial setup or voice preferences, close that window to continue to Tools. Neither command starts an external session or enables parallel work. These are development source commands. Use version 0.11.0 or later. The installed v0.10.0 build does not offer these flags.

## Let an MCP client use the running app

1. From the tray, open **Tools → External agents**. Jester shows the programs it found. Choose **Connect** on a card, read what will be written, then **Connect** again. This is once per program.
2. If the card says so, start a new session in the program. Ticks show how far it got; the last one appears only when the program itself asked Jester for something.
3. Choose who does the thinking (**Jester Agent**, **Direct Control** or **Hybrid**), what of the screen the program gets, and how often you are asked ([what each means](PHASE-6.md)). Ask the program: “Use Jester to open Calculator and calculate 847 × 36.” In *Ask for approval* one question appears; denying it leaves Calculator closed.
4. Access ends by itself after the time shown. **Renew access** gives it again, **Disconnect** or **Stop everything now** ends it at once. The program's configuration stays as it is.

There is no key in the program's configuration. Another program running as your user could still pretend to be a connected one, so use a trusted account, check questions and review results before sharing. Pictures of your screen go to the company whose model the connected program uses. [Permissions, phone setup and test evidence](PHASE-6.md).

## Other controls to try

Use **Settings → Search** in the running app. Try “MCP” for both connection directions, or search for “Swarm”, “Orchestrator”, “estimate”, “Excel”, “workflow”, “calendar” or “Android”. The shortcut scrolls to the control without enabling it. Disabled options show their requirements.

| Where | What to try | Limits and evidence |
|---|---|---|
| Settings → Advanced → Open performance profiler | Finish a command and refresh. Copy numeric timing data as CSV. | [Measurement boundaries](PHASE-1.md#local-performance-profiler-on-featurejester-10) |
| Tools → Parallel tasks | Check this PC again. Read the hardware profile and any reason given for limiting workers. Say “Jester, swarm” for help. | Pentium and Celeron retain single background work. [Thresholds and tests](PHASE-3-4.md) |
| Numbered circle on the pill or Tools → Parallel tasks → Active tasks | View worker activity, findings and controls. | Cursor markers show task targets. Only one task owns the physical mouse. [Desktop coverage](PHASE-3-4.md) |
| Tools → Parallel tasks → Estimate time and cost | Type a goal below Orchestrator and preview team size and spend before starting. | [Model time assumptions](PHASE-2.md#previewing-research-and-choosing-a-team-size) |
| Tools → Parallel tasks → Allow automatic Orchestrator research | With the extension paired, Swarm enabled and sufficient resources, ask “Compare Chrome and Firefox”. | [Supported requests and cost](PHASE-2.md). Some requests use the ordinary agent. |
| Tools → Parallel tasks → Review Maps results for Excel | Review supported two-city research results and choose a new file. | [Evidence limits and raw export measurements](PHASE-2.md#local-excel-export-on-the-10-branch) |
| Settings → Providers → Choose how to run Jester | Check the recommendation and supported Ollama download. | [Offline test and data destinations](PHASE-5.md). Voice and research have separate settings. |
| Tools → Skills → Suggest repeated workflows until Jester exits | Review a suggested skill after repeating an eligible successful task. | [Opt-in, session-only suggestions](PHASE-7.md) |
| Tools → Schedule → Morning briefing | Select a local calendar export, review a day and edit meeting notes. | [One read, no background sync](PHASE-7.md#local-calendar-and-morning-briefing) |
| Android Home → Ask about a photo | Review a camera preview and the chosen destination before sending. | [Provider charges, privacy and simulated checks](PHASE-7.md#ask-about-a-photo-on-android) |

See [raw measurements](data/) and [test history](BUILD-STATUS.md). Results from simulated workflows and Linux hosts do not establish Windows, macOS or phone performance.

## Optional separate Android development preview

The regular 0.14.2 APK updates the release app. The following applies only to a separately built preview.

Choose **Jester Preview** in the launcher. This development APK for Android 11+ has a local development signature and its own app ID, preferences, pairings and grants. It does not update the store or GitHub release. Use one Jester accessibility service and one listener at a time. Keep the release's services off during preview tests. Grant only the capabilities needed for your test. Removing the preview deletes its app data. Forget the preview pairing on the computer too.

## Review an exchange with a paired device

1. Pair the two development builds in **Tools → Phone** and **Home → Your computer**. Finish any screen task first.
2. On the computer select the connected phone and click **Shared conversation**. On the phone open the computer card, then **Together → Shared conversation**. Wait for **Connected** on both.
3. Type a short note or use **Load last exchange** after a successful local task. Check for sensitive details, edit and click the send button. Confirm the receiving screen shows exactly your reviewed text. Try “Open Firefox” as a note. Firefox should stay closed.
4. Select and copy text if you want to use it in another task. **Close and clear** before starting the follow-up. Check that both views close and reopening starts empty. The clipboard and original logs are separate.

The desktop Settings search also finds **Shared conversation**. [Limits and deletion](PHASE-7.md#shared-conversation).

## Let Jester choose a faster model for a research role

1. In **Settings → Models**, measure the models you want to compare. These short tests can incur provider charges.
2. Open **Tools → Parallel tasks → Research models**. The menus include your planner choices, currently pinned models and recent tests. Leave **Planner chain** selected to keep your usual fallbacks. To authorize a choice, pin a primary and select an alternative from the same provider. Check the displayed reason before saving. Readers see page text. The coordinator sees the request and reports. The provider can route calls to another host.
3. Try **Estimate time and cost** with “Compare Chrome and Firefox”. Estimating sends nothing. Use **Active tasks** to see models actually used on a run. Start a real task only if you are comfortable with the destinations and potential cost.
4. To undo model selection, choose **Off** for each alternative. Select **Planner chain** for each primary to restore the original fallbacks. Save. These settings apply to new research tasks.

## Try an automatic comparison

In the development build, try “How does Firefox compare to Chrome?”, “Vergleiche Jester und OpenUltron” or “क्रोम और फ़ायरफ़ॉक्स में क्या अंतर है?” without a special command. On desktop use **Tools → Parallel tasks** to check capacity and preview the decision first. The local matcher recognizes [specific product names and sentence forms](../spec/research-pairs.json). Research still requires working models, browser access and budget. A private request such as “How does Chrome compare to my files?” should stay single.

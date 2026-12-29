# Local MCP over standard input and output

Run `jester mcp-stdio` from an MCP client using a private child process with piped stdin and stdout. It only exposes `jester_info` by default. No network endpoint starts. The ordinary Jester app has no inbound server, thread or polling for this feature.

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

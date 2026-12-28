# Desktop queues and capacity

## How to try the prototype

Use Tools → Parallel tasks. On supported Windows PCs with Act mode and Stay ready, explicitly enable parallel Windows programs. Ask “in the background, in Notepad, …” and then name another supported open app the same way. The second process can begin in another queue. The same process stays serialized, even across different windows. The target process is checked at pickup, observation, action and when bringing its window forward. Handle and PID reuse together is still possible. Both lanes share one approval-card lock. Jobs using this option have no file or MCP tools. A desktop app may still modify its own data through its UI.

Ask “swarm status” to see progress and available usage in the pill. “Pause task two”, “resume task two” and “stop task two” are scoped. A pause applies between safe steps. A model request or input already in progress may finish. Answer visible approval cards directly. “Stop everything” stops foreground and background work. Disable the Windows option to return future submissions to the ordinary queue.

| Platform | Current verification | Remaining |
|---|---|---|
| Windows UI Automation | Scheduler, process reassignment, single target, stale controls and serialization with simulated handles | Real windows, takeover and a spreadsheet write in a disposable document |
| Linux | Live Chromium comparison, separate X11 and virtual worker tests | Maps and Firefox overlap and permissioned spreadsheet trial |
| macOS | Existing foreground and browser support | Device verification |
| Android | Existing paired web controls | Native changes on platform branch |

There is one physical mouse and keyboard owner. The prototype uses supported Windows UI Automation controls. Separate browser tabs still share cookies. Firefox uses the foreground, and hidden map canvases may have no usable text. Do not interpret these results as isolated browser profiles, multiple physical cursors or completion of the Maps scenario.

## Capacity

Advanced settings → Background workload. Economy blocks new pairs. Balanced uses Orchestrator thresholds for native pairs. Performance retains the standard Swarm hardware minimums for native pairs. Browser thresholds remain unchanged. The default stays Balanced. Pentium and Celeron exclusions remain. Linux and Windows use battery charge while discharging and busy CPU tick deltas at admission and while active workers are thinking. Low charge at or below 20% or at least 95% busy across recent samples defers new pairs for ten seconds. No idle timer. These are provisional limits. No macOS battery or CPU sample here. The first CPU sample has no interval. A machine under pressure can still slow down. Active jobs and approvals are preserved. Provider latency and battery calibration need physical testing.

## Evidence

[44 raw scheduler trials](data/window-queues.csv) at 6815173 from `python bench/window_queues.py --out trial.csv`. Same Linux host as Phase 1. Round zero is warmup. Ten measurements per condition. Both jobs each wait 40 ms in place of a real app. Eligibility and window handles are simulated. No model calls. Alternate the switch order. Resource use includes the scheduler and a 1 ms completion check. Other live measurements overlapped. Use these numbers only to check overlap.

| Processes | Parallel option | Median ms | p95 ms | Median CPU ms |
|---|---|---:|---:|---:|
| Different | Off | 83.53 | 104.84 | 4.98 |
| Different | On | 46.61 | 83.23 | 4.84 |
| Same | Off | 83.95 | 105.04 | 3.74 |
| Same | On | 82.23 | 99.44 | 3.17 |

All jobs were recorded once. Five native Windows cases were skipped on Linux. A separate voice test confirms the scoped “pause task two” survives the hands-free stop-word detector.

### Integration changes

2627afe rechecks Act mode and the parallel window permission before starting queued isolated work. It defers a new window submission when the second lane is still winding down after revocation. Research status now shows pause state and available worker usage. 103 focused checks passed. [Real public Maps read failures and subsequent checks](PHASE-2.md#maps-evidence-after-live-checks) remain distinct from the scheduler benchmark. Browser workers continue to share the signed-in extension profile.

### Linux overlap test

[Two attempts](data/phase3-overlap.csv), candidate 824d9a7, Xvfb/Openbox, Chromium extension and Firefox ESR 153.5.1 with disposable profiles. A Python harness directly invoked two BackgroundDevice reads of the public Maps searches above, then launcher.open_app("Firefox") as the reads started. After those operations it invoked docs.write in a temporary test directory to create an Excel workbook with the two city names, read durations and whether the URLs were Maps paths. The harness reopened it with openpyxl and verified both city and outcome cells. No model or physical approval was involved. This checks the individual operations and their overlap. It does not exercise a complete spoken request, a user-approved write or a Windows desktop.

The first spreadsheet destination was inside the configuration directory. Jester refused the write. The harness also hit a temporary-directory cleanup error. The second attempt used separate configuration and document roots. One Firefox window was in front at the end. The reads and launch took 6.519 s together, and the workbook check took 42.2 ms. No Maps listings were returned. The Firefox process logged a crash dump during forced X11 teardown after the observations. The Python test exited successfully. Do not count this as successful lead generation or a clean Firefox shutdown. No public demo.

### Shared pressure status

3b37388 passes the session's admission state to Tools. A manual recheck now honors CPU and battery cooldowns observed by active workers. The same check leaves a single background task available. The interface also distinguishes the unchecked Windows option from an enabled one and identifies automatic public research. 26 focused application, Tools and admission tests passed, including a simulated pressure and recovery sequence. Roll back by reverting 3b37388 if necessary. No new polling or permanent worker.

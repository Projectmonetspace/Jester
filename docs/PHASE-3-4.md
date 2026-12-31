# Desktop queues and capacity

## How to try the prototype

Use Tools → Parallel tasks. On supported Windows PCs with Act mode and Stay ready, explicitly enable parallel Windows programs. Ask “in the background, in Notepad, …” and then name another supported open app the same way. The second process can begin in another queue. The same process stays serialized, even across different windows. The target process is checked at pickup, observation, action and when bringing its window forward. Handle and PID reuse together is still possible. Both lanes share one approval-card lock. Jobs using this option have no file or MCP tools. A desktop app may still modify its own data through its UI.

Ask “swarm status” to see progress and available usage in the pill. “Pause task two”, “resume task two” and “stop task two” are scoped. A pause applies between safe steps. A model request or input already in progress may finish. Answer visible approval cards directly. “Stop everything” stops foreground and background work. Disable the Windows option to return future submissions to the ordinary queue.

| Platform | Current verification | Remaining |
|---|---|---|
| Windows UI Automation | Scheduler, process reassignment, single target, stale controls and serialization with simulated handles | Real windows, takeover and a spreadsheet write in a disposable document |
| Linux | Chromium comparison, X11, virtual worker and Firefox overlap | Useful Maps results and permissioned spreadsheet trial |
| macOS | Existing foreground and browser support | Device verification |
| Android | Paired web controls and scoped stops on a simulated phone | Physical phone and network changes |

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

### Native browser clicks on Linux

A real Chromium test intermittently missed a click after the browser confirmed the pointer was over the intended button. The test deliberately uses a local page that ignores a scripted click. It then checks that stale coordinates are refused and exactly one native click lands after a fresh observation. A failure leaves only the scripted event in the target's log. No model, external site or user data. Linux, Xvfb, Openbox, fresh browser profile per invocation and the shipped extension. Some runs overlapped the regression suite. These are small diagnostic samples under variable load.

| Raw attempts | Passed | Median native input ms | Median input CPU ms | Median release wait ms |
|---|---:|---:|---:|---:|
| [Original at fb89619](data/phase3-click-before.csv) | 4/5 | 68.13 | 3.25 | No wait |
| [Skip second movement at 483539f](data/phase3-click-after.csv) | 3/5 | 5.18 | 1.08 | No wait |
| [Same code with event tracing](data/phase3-click-probe.csv) | 1/3 | 7.96 | 1.31 | No wait |
| [Wait for release at ce8533a](data/phase3-click-final.csv) | 8/8 | 2.65 | 1.34 | 94.34 |

[Trusted events on the test page](data/phase3-click-events.csv) show both traced failures pressed the button at (179, 44) but released outside at (−39, −112), after the pointer had moved home. In the eight corrected trials the press, release and click all reached the target. The extension listens for a trusted pointer release in the element's frame, discards the listener after 400 ms at most under normal timer scheduling, and stores no coordinates. Linux waits up to 150 ms for the reply before restoring a shared pointer. A lost connection, navigation or timeout never triggers another click. The event only synchronizes pointer restoration. The application must still verify the outcome. Native input stops if the pointer moved during verification. Normal DOM clicks and Windows and Mac input do not wait for this reply.

The timing wrapper records InputDriver.click wall and process CPU time including a position check, excluding the initial move and hover check. The wait is separate. Removing the second movement alone saved time but failed the reliability check. Revert ce8533a to remove synchronization or 483539f to restore the second movement. Both previous versions had misses.

### Local browser connection

The extension uses authenticated HTTP on loopback. Python writes response headers and body separately. With small replies on a persistent connection, the second write can wait for acknowledgment of the first. ec6378a enables TCP_NODELAY only on the local browser server. No change to message authentication, connection lifetime, browser permissions, provider sockets or idle behavior. Revert ec6378a to restore the previous transport while retaining release synchronization.

[Initial controls](data/phase3-browser-control.csv) at 98f01b9 passed ten times. The original test tried to override Link.start after a module fixture had already started the server. The nodelay column there is the requested setting only. Exclude these rows from the comparison. The corrected [five alternating pairs](data/phase3-browser-pairs.csv) at fa8616b read the actual option on new sockets. All ten matched and passed, with exactly one native click each. The separate production option test observed zero before the change and one after it.

| Metric, median / nearest-rank p95 in ms | TCP_NODELAY off | TCP_NODELAY on |
|---|---:|---:|
| Release wait | 94.95 / 102.68 | 24.82 / 30.76 |
| Native input plus release wait | 101.03 / 106.43 | 28.14 / 32.44 |
| Entire test body | 7,048 / 7,207 | 5,325 / 5,581 |
| Test body Python process CPU | 231 / 276 | 211 / 257 |

The test body includes pairing, page load, observation, typing, scrolling, checks and deliberate waits. Browser startup and shutdown are outside it. The p95 is the maximum of five trials. Same Linux host, two CPU quota, Python 3.12.14. No warmups removed. With Playwright Chromium and Openbox available, use the [pytest plugin](../bench/browser_click.py) from the repo root in an isolated test environment. Use a fresh CSV for each series.

```sh
export TIMINGS="$PWD/trial.csv"
ATTEMPT=0
for option in 0 1 1 0 0 1 1 0 0 1
do
  ATTEMPT=$((ATTEMPT+1))
  export ATTEMPT JESTER_BENCH_NODELAY="$option"
  xvfb-run -a python -m pytest -p bench.browser_click -q -rs \
    desktop/tests/test_extension.py::test_pairing_then_everything_a_task_needs
done
```

### Background reads on public sites

[Original order](data/phase3-browser-reads.csv) at 433d965 and [reverse order](data/phase3-browser-reads-reverse.csv) at ec6378a. Same harness and explicit socket override for each trial. Fresh browser per setting, two separate tabs with the [British Museum](https://www.britishmuseum.org/visit) and [National Gallery](https://www.nationalgallery.org.uk/visiting/plan-your-visit) public pages. Each measurement reads both loaded tabs through BackgroundDevice. The host, institution name and Friday text matched in all 72 pairs including warmups. This verifies retrieval only. No model calls, no spend. It excludes browser startup, navigation, reasoning, speech and answer generation. The Linux regression suite overlapped part of the first run and the second run. Do not extrapolate to Windows or a whole research task.

| Order and workload | Off median / p95 ms | On median / p95 ms | Median Python CPU ms, off → on |
|---|---:|---:|---:|
| Off first, sequential | 131.32 / 151.18 | 73.54 / 162.53 | 3.50 → 2.94 |
| Off first, parallel | 117.27 / 146.75 | 58.84 / 70.61 | 4.44 → 3.74 |
| On first, sequential | 123.93 / 139.84 | 67.15 / 131.10 | 3.49 → 3.56 |
| On first, parallel | 109.55 / 148.56 | 57.13 / 127.32 | 4.85 → 3.61 |

Eight measured observations per condition after step zero, alternating sequential and parallel order. Nearest-rank p95 is the maximum. Median time fell in all four comparisons. The first sequential p95 rose by 11.35 ms. Process CPU excludes Chromium. Run [bench/browser_reads.py](../bench/browser_reads.py) with `--out first.csv` and again with `--reverse --out second.csv` on an isolated X display with Openbox, Playwright Chromium and the desktop environment installed. It makes public web requests and stores only result labels and measurements.

## Active tasks in the 1.0 development branch

Click the numbered circle on the pill, choose **Active tasks** in the tray or use **Tools → Parallel tasks → Active tasks**. The lower badge counts foreground, background and coordinating tasks plus unfinished research workers. The upper badge still counts waiting foreground commands. Clicking the pill text keeps the existing behavior. The new panel refreshes twice a second only while open. It clears task details when hidden.

Select a task for its target, progress, model use and available charges. In-flight team details include sources and individual findings while the group is running. Usage reflects reported calls for the rows still listed. It can be incomplete during execution. Unpriced calls are flagged. This is not a billing ledger. Closing the panel leaves the task running. Stop cancels one current row or the coordinator group if selected. Stop all clears waiting work too. Pause applies between actions to current supported tasks. A request already sent can finish. Phone jobs and pending cards require their own controls. Later arrivals are outside the pause. Active tasks never approves an action.

Remaining checks include real physical takeover, independent virtual cursor positions, actual Office, browser and Windows accessibility overlap, complete per-application progress and client-specific cost reconciliation. The task manager is a view of the underlying workers and does not create new operating system input devices.

### Responsiveness comparison with v0.10.0

[All 360 measurements](data/agent-ui-responsiveness.csv) from six pairs of alternating Linux source processes at 59db32a and 3bd0a13. Run `xvfb-run -a env QT_QPA_PLATFORM=offscreen python bench/responsiveness.py --before ../jester-010-base --out trials.csv --rounds 6`. Xvfb, two CPU quota, 8 GiB container. The new manager and MCP session stayed closed. First bar is the first invocation in each process. Idle CPU is a three-second sample after three seconds to settle. Private memory is MiB. Each command trial uses a simulated scroll with a fake device, no microphone, no live model and no spend. Command sample 0 is warmup. All 264 including warmups had one action and zero calls. Dispatch here measures the core agent and excludes the desktop task UI and speech.

| Measure | Samples per build | Baseline median / p95 | Candidate median / p95 |
|---|---:|---:|---:|
| Startup to ready pill, ms | 6 | 845 / 1250 | 860 / 1030 |
| First command bar, ms | 6 | 7.19 / 8.94 | 9.06 / 12.36 |
| Warm command bar, ms | 30 | 1.90 / 5.18 | 1.94 / 5.16 |
| Idle CPU, % of one core | 6 | 0.230 / 0.402 | 0.349 / 0.485 |
| Private memory, MiB | 6 | 93.56 / 93.73 | 93.28 / 93.50 |
| Ready command dispatch, ms | 60 | 16.61 / 21.71 | 16.79 / 24.27 |
| Pending tool discovery dispatch, ms | 60 | 17.58 / 20.70 | 16.43 / 23.57 |

No demonstrated overall speed gain. First bar and idle CPU were higher. Six-sample p95 is the maximum. Remeasure with active work, on packaged builds and physical hardware. The later profile changes are excluded.

## Hardware profiles and active research in the 1.0 branch

At c9456c9 open Settings → Advanced → Hardware profile. Automatic is the new default. A saved manual choice remains a ceiling. Tools → Parallel tasks shows the detected and effective profiles. Smaller selections can restrict work. A higher selection cannot grant permission or override a low hardware score. These are starting limits, subject to physical device tests.

| Highest qualifying tier | Minimum logical processors and usable RAM | What is eligible |
|---|---|---|
| Economy | Fallback, including Pentium and Celeron | Ordinary local tasks, configured models, one background task. Early app opening off |
| Balanced | 4 and 7.5 GiB | Two requested browser tasks with 3 GiB available, optional early opening with 1 GiB available |
| Performance | 8 and 15.5 GiB | Also eligible for two independent Windows queues and research teams with 6 GiB available |
| Workstation | 12 and 31.5 GiB | Same tested concurrency caps for now |

At 90bcfe9 the research scheduler checks remaining memory, CPU ticks and battery where supported. Between steps, it lets one reader continue under pressure, two with 6 to under 8 GiB available, or up to three at 8 GiB available. A recently admitted group can start before the next active sample. A 10-second cooldown applies after low battery, heavy CPU load, low memory or two successive model responses of 10 seconds or longer within a minute. No probe request goes to the model. A waiting reader can be stopped and does not hold the physical mouse. The task time limit continues to apply. Low memory can still prevent a new team from starting.

The slowdown rule affects read-only research workers. Automatic throttling of arbitrary desktop input, GPU/VRAM, independent network latency, macOS battery pressure, continuous vision and thermal behavior still need work. No Pentium, macOS, Windows or Android hardware measurements are implied by Linux unit tests.

## Virtual cursors and takeover

7faa56a adds a marker next to each applicable background task in Active tasks. It represents the last accepted target relative to that worker's viewport. Select a row for coordinates and dimensions. The marker appears only after the device reports success and may reflect an earlier view after scrolling. No live screenshots, extra input injection or polling while hidden. Tasks without a target, including research that only reads page text, have no marker. 57 tests passed including independent views, stale task replacement and a scripted browser approval with no cursor before approval.

8fb5022 reuses the existing Windows global listeners. Click or scroll in a worker's process or type there to pause its task. Resume in Active tasks after finishing. Hover alone does nothing. Unresolved ownership pauses active native tasks conservatively. UI Automation already in flight may finish. This depends on working global listeners and OS event classification. Same-process windows share the pause. The next action must have a fresh observation after interruption. Browser tabs do not use this process check. 135 overlapping Linux tests passed with simulated Windows input and processes, including negative screen coordinates, unrelated processes, ignored injected clicks and stale targets. Test on real Windows before making a reliability claim.

## Delayed task updates and macOS processor samples

fe77324 timestamps the existing desktop task-count notification when it is sent. If processing that notification takes 500 ms or longer to begin, the shared admission guard reduces research to one reader for ten seconds and delays new parallel work. No additional timers. It ignores the sample if a worker holds the hardware lock. This checks responsiveness only at task events. The threshold is provisional. macOS active samples can now use HOST_CPU_LOAD_INFO and release the host port after each read. Windows and Linux continue to use their existing CPU sources. 40 focused Linux checks passed including simulated Mach counters, timing, contention and recovery. Physical CPU/battery behavior and GPU telemetry remain unverified.

## Active memory and Linux graphics readings

The first research reader now checks available RAM even after a recent processor check. A reproduced case with 6 GiB available returned three readers before the fix. The retest correctly returned two. CPU and RAM sampling use separate timestamps.

On Linux, active research can read GPU busy and VRAM counters from the same already active DRM device if its driver exposes them. No subprocess, background timer, device identifier or telemetry. The sample is shared across readers for five seconds. At 95% GPU busy and at least 90% VRAM use on one device the scheduler allows one reader for ten seconds, then checks again at a worker boundary. Tools → Parallel tasks → Check this PC again displays the last available research sample. Unsupported or suspended devices do not contribute. These are provisional thresholds. The Windows and macOS GPU paths are still open.

[Raw measurements](data/graphics-admission.csv) from python bench/graphics_admission.py --out trial.csv. Synthetic driver files on Linux, fixed test CPU and memory, 10 measured rounds after one warmup. Median first normal check 205 µs, subsequent 1,000 checks averaged 3.95 µs per check at the median. Economy skipped the probe in every round and its warm guard measured 0.074 µs. Real GPU latency and thermal effects remain unmeasured. This host had no DRM card.

130 checks passed initially. The expanded group had 179 passes and a failure when the CPU-only cooldown test saw actual low RAM during Android packaging. With available RAM fixed in that fixture, 180/180 passed. Separate tests cover low memory, missing counters, suspended GPUs, a stalled driver, simultaneous readers and cooldown recovery.

## Two active tasks under pressure

A paired browser task or parallel Windows app in the second lane can now show **Waiting for resources** in Active tasks and Swarm status. The shared monitor was previously sampled without delaying an active pair. At an action boundary the second worker checks RAM, CPU, battery and recent UI or response pressure. When busy it yields before obtaining another observation. A task already executing can finish that action. The worker does not hold a physical input lock, approve anything, interrupt the first task or resume a user pause. It can continue if the first task finishes, pauses or waits on an approval. The original task time limit still applies. Stop wakes the wait directly.

The active check now also accepts a discharging internal battery from macOS IOKit. It excludes an external UPS and AC power. macOS checks ran with simulated functions. Linux skips malformed battery entries. No listener, subprocess, polling during idle or new package is required.

[Raw pressure timings](data/pair-pressure.csv) from `python bench/pair_pressure.py`, Linux, synthetic 750 ms UI delay, no network, app actions, model or spending. With the shared RAM sample already cached, ten runs of 1,000 checks took a median 2.973 µs per check while both tasks were active, 0.688 µs when the first was done. For ten blocked trials where the first task finished just after waiting began, the median time to return was 249.133 ms (the retry interval is 250 ms). Median waiting-thread CPU was 95.258 µs for that wait. For ten Stop trials wake-up took a median 0.061 ms and maximum 1.114 ms. These are local scheduler measurements. No physical PC load or battery life is inferred.

## Graphics cards on Windows and Mac, and the network by itself

New in 0.12.0. Read only while several tasks run, by a worker, every 5 seconds at most. Nothing runs in the background for it.

| System | Where it comes from |
|---|---|
| Windows | The counters behind Task Manager (GPU Engine, GPU Adapter Memory). The size of the card's memory comes from DXGI. |
| macOS | The statistics of IOAccelerator. |
| Linux | The open drivers under `/sys/class/drm`, as before. New: NVIDIA's own library, and only if the card is already awake. |

At 95% busy with 90% of its own memory full, one task runs at a time for ten seconds. A chip that works in the computer's memory says so in
Tools, Parallel tasks and never triggers this by itself, because that memory is watched already. With two cards, one card's work is never put
together with the other's memory.

**Network.** Jester now knows how long a new connection to a provider takes without the model's part (name, address and one round trip). If two in a
row take 1.5 seconds or more, fewer tasks run at once for a while. The last value stands in Performance as "Latest new connection to a provider". A connection through a proxy
isn't measured. The limits for the card and the network are first guesses, not measured ones.

**Slow models** now also slow down the tasks of one request, not only research.

Checked with made-up counters in `desktop/tests/test_gpu.py`. Its last test asks the real computer; this Linux machine has no card. No card under load was tried.

## Tuning after 0.12.0

**A page on the screen and a tab in the background at once,** with a real model, real Chromium and real mouse input. This never worked on pages in the old style (without a document type): Jester's check of what lies under the mouse only counted links there, so it wouldn't click a list or a date field. Fixed, and in the front tab a list, date or slider is now set in one step, as it was in background tabs. The same two tasks then succeeded in every run: 14 to 14.5 s with the first fix (2 runs), 5.4 to 7.2 s with both (3 runs). It asks before it saves, as before. `desktop/tests/old_page_test.html` keeps this from coming back.

**The limits under real load,** on a Linux computer with 4 processors and 15.7 GiB ([raw](data/tune-pressure.csv), `python bench/pressure_live.py --out new.csv`, one run):

| | Held back after | Let go again after |
|---|---:|---:|
| Nothing going on | never (0 of 48 checks) | |
| One processor busy | never | |
| All processors busy | 3.0 s | 9.0 s |
| Memory nearly full | 4.0 s | 5.0 s |

A check takes 15 µs (longest 2.04 ms), 0.03% of one processor while a task waits, and nothing otherwise. Not measured: a graphics card, a battery, a Pentium, Windows or a Mac.

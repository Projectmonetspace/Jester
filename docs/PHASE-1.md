# Phase 1 responsiveness measurements

## What changed

In [Agent.run](../core/jester_core/loop.py) the loop waits to select the tool catalogue until it has no queued local actions. A failed local action can still reach the planner with current tools. The catalogue is selected once per task that needs it, before its next observation. [Kit](../core/jester_core/tools/kit.py) can wait for MCP servers to connect. [DesktopApp](../desktop/jester_desktop/app.py) allows up to two seconds for resident sessions and thirty seconds for one-shot use. Those are ceilings, not typical delays. Already connected servers usually add little.

The [window parser](../desktop/jester_desktop/window_commands.py) now accepts “Jester, could you minimize the Chrome window for me, please?” and a trailing “, please” on app lists. It still parses the entire list before acting. The fast path for ordinary “minimize Chrome” was already in v0.9.0. Speech transcription may still use a provider. Neither the audio recognizer nor the launcher changed in this increment.

## Paired results on Linux

[Raw comparison, 360 rows](data/phase1-paired.csv) • v0.9.0 at 56cb348 versus f3d88ac, application changes in a37c957. Six alternating rounds, all completed. The 240 timed commands and 24 warmups each produced one simulated downward scroll, zero planner calls and a successful result. Every baseline command queried the source once. Every candidate command skipped it.

| Metric | Samples per build | Baseline median | Candidate median | Baseline p95 | Candidate p95 |
|---|---:|---:|---:|---:|---:|
| Dispatch with 200 ms source delay, ms | 60 | 220.76 | 15.93 | 233.38 | 24.80 |
| Completion with delay, ms | 60 | 255.65 | 47.58 | 277.32 | 67.34 |
| Process CPU with delay, ms | 60 | 55.53 | 47.53 | 77.18 | 67.32 |
| Dispatch with tools ready, ms | 60 | 18.42 | 16.25 | 22.08 | 27.54 |
| Completion with tools ready, ms | 60 | 51.47 | 45.81 | 62.75 | 72.89 |
| Process CPU with tools ready, ms | 60 | 51.40 | 45.80 | 62.14 | 72.87 |
| Startup to ready pill, ms | 6 | 935 | 920 | 1,320 | 1,120 |
| First bar open, ms | 6 | 8.76 | 9.81 | 11.14 | 11.53 |
| Warm bar open, ms | 30 | 2.81 | 2.65 | 7.48 | 6.86 |
| Idle CPU, percent of one core | 6 | 0.246 | 0.282 | 0.469 | 0.644 |
| Private memory, MiB | 6 | 93.16 | 93.30 | 93.18 | 93.41 |

**Interpretation** — Avoiding the imposed wait improved median dispatch in all six pairs. With tools already ready, the candidate had a lower median dispatch in four pairs and a higher one in two. Its pooled p95 was 5.45 ms higher, and completion p95 was 10.14 ms higher. The normal case needs a longer repeat under controlled load. Startup, first bar, idle CPU and memory varied slightly in both directions. No startup optimization or Windows performance claim follows from this run.

## Method and reproduction

Use two clean source checkouts with the same environment. From the candidate repository, with workspace dependencies installed, run the following commands on Linux.

```bash
git worktree add --detach ../jester-before 56cb348ce5cc19ef8ce74c69154c795baae43a8c
QT_QPA_PLATFORM=offscreen xvfb-run -a python bench/responsiveness.py \
  --before ../jester-before --rounds 6 --out trial.csv
```

The [runner](../bench/responsiveness.py) alternates which checkout goes first. Each checkout and round uses separate processes for commands and the UI, each with a fresh temporary Jester profile. No microphone, hotkey listener, real input, network model or live external tool is needed. Existing output files are protected. Use a new filename for repeats.

- **Machine** — Debian 13, Linux 6.18.64, Intel Xeon Platinum 8573C host, two CPU quota, 8 GiB container limit, Python 3.12.14, Pillow 13.0.0 and PySide6 6.12.1. Normal bytecode caching. Filesystem cache left intact.
- **Commands** — Time from the start of `Agent.run` to entry into simulated device input, and separately until the call returns. Real tool selection, risk gate and observation processing. Simulated 1920 × 1080 screen, fixed scroll command, disabled task logging, fake planner, zero settle delay. One condition has an immediate MCP source, the other imposes a fixed 200 ms delay whenever the source is queried. This tests the cost of a particular wait. It cannot estimate the prevalence or duration of waits on real PCs.
- **Samples** — Each command process alternates the ready and pending conditions. Sample 0 for each is warmup, retained in the CSV. Samples 1–10 are timed comparisons. CPU milliseconds span the whole command. A correct result requires one downward scroll, task success and zero planner calls.
- **UI** — From OS process start through profile setup, DesktopApp creation, tray, ready state and five Qt event passes. The paired run checks Qt visibility. First open and five more bar opens each include an event pass. CPU is percent of one core across about three seconds after three seconds of settling. Private memory is sampled at the end. This measures a source startup with the browser link off. The packaged loader, display latency and full resident startup with hotkeys and microphone are outside this test.
- **Summary** — Median and nearest-rank p95 across individual samples. With six launches the reported startup p95 is the maximum. Small shifts in those timings are inconclusive. No spend or live model requests.

[Initial baseline](data/phase1-baseline.csv) used d06ee73 before product edits. The runner's sole checkout label was “candidate”. It supplied the original diagnosis. Keep it separate from the alternating comparison.

## Voice reliability

[All 160 clips](data/phase1-voice.csv) were run against the a37c957 application with the CSV recorder added in f3d88ac. Run `python bench/windows_voice.py --out voice.csv` with eSpeak NG, ffmpeg, Vosk and the local English wake model installed. The clip ID indexes the combined COMMANDS and OTHER lists in [windows_voice.py](../bench/windows_voice.py) starting at one. Two synthetic English voices, US and British, at 152 and 190 words per minute. This used eSpeak NG 1.52.0, ffmpeg 7.1.5 and Vosk 0.3.45 on Linux. The Python suite was running concurrently, so decode times are diagnostic only.

The shortcut fired correctly on **11 of 12** eligible clips. It missed “minimize Chrome” in the faster US voice. All 148 other clips stayed on the fallback path. **Zero wrong shortcuts** in this set. Median final decode 110.77 ms and p95 200.94 ms. No ordinary transcription, physical window action or end-to-end task completion was measured by this test. A miss may still incur a transcription call. The new wording is covered by the separate post-transcription tests.

## Verification record

- Linux under Xvfb with Qt offscreen, `python -m pytest -q -rs --tb=short --durations=8` reported 3,488 passed and 52 skipped. Ruff F821/F823 passed. The full run preceded the test-only fixture repair below.
- Adding Openbox 3.6.1 enabled a real X11 window-state check. Three test windows minimized in 87.5 ms and repeating the request detected existing minimized states in 21.7 ms. Each observation was a single run. The four additional virtual worker checks in desktop/tests/test_workers.py passed, covering a complete form task, two moving-target cases and shutdown.
- Two optional recording tests initially failed before audio decoding. Their old model lookup override no longer affected the integrity-checked loader. Commit 466130c copies the supplied model to each isolated test home. Rerunning core/tests/test_wake.py and desktop/tests/test_hands_free_privacy.py with Vosk and JESTER_TEST_WAKE_MODEL passed all 152 tests. These include recorded audio and a simulated microphone and cloud. No production voice code changed. These counts overlap the full suite.
- Other platform, dependency and browser skips remain. No paid tests, installer benchmarks or physical Windows, Mac or Android runs for this increment.

## Next checkpoint on real devices

1. Compare v0.9.0 and a package built from the branch with the same packaging options. Keep portable and installed trials separate. Record CPU model, memory, OS build, power profile, package type, speech settings and which features are eligible. Preserve hardware restrictions.
2. Use `jester-cli.exe measure --idle 10 --out <unique-file>` from each Windows build in a clean test profile. Save the final JSON line and record failures. Alternate the order. Collect fresh-process and repeated launches separately. Capture the real first visible pill and the time to interactive hotkeys independently of the measure command. Repeat on Pentium and a modern machine.
3. In a controlled desktop session, test typed, push-to-talk and hands-free commands. Minimize File Explorer, Chrome and ChatGPT in sequence, then repeat with one missing, already minimized and blocked. Expect no launches, duplicate inputs or planner calls on recognized local commands. Check the faster US speech case, corrections, stop during an action and denial. Distinguish transcription from planning.
4. Compare a real scroll with tools ready and connecting. Include a forced failure followed by a planner turn. Measure wall time to first input and completion, outcomes, provider calls, CPU, private memory and idle cost. Keep raw sanitized timings and count unsuccessful trials. Separate approval wait and speech processing. Check [voice timing guidance](VOICE-LATENCY.md) before changing recognition.
5. Verify Linux and macOS desktop behavior and the Python Android bridge where relevant. A native Android app build uses separate Kotlin code. Record remaining gaps before Phase 2. See [build status](BUILD-STATUS.md).

## Longer repeat before Phase 2

[All 704 rows](data/phase1-repeat.csv) on Linux, 56cb348 versus 9932bf5. Same simulated workload and method, command processes only, 16 rounds with 160 measured commands and 16 warmups per condition per build. Used `--only commands --rounds 16`. All trials had one scroll, zero planner requests and no errors. Tools-ready dispatch median/p95 changed from 16.42/31.17 ms to 15.31/26.59 ms. Completion changed from 45.01/85.36 to 42.72/70.12 ms, CPU from 44.95/85.19 to 42.34/70.12 ms. The earlier p95 regression did not recur. CPU time varied too, and the host was shared. These trials do not establish a general improvement when ready. With the 200 ms delay, dispatch changed from 218.03/232.00 to 15.13/28.30 ms. Physical checks remain open.

## Frozen Linux runs during integration

Built 56cb348, 824d9a7 and 0c5eec7 in disposable build directories using Python 3.12.14 and PyInstaller. [Build conditions](PHASE-5.md#linux-distribution-checks) include the cloud runtime's CA policy file and temporary PortAudio loader setup. Linux Xvfb with Qt offscreen, Intel Xeon Platinum 8573C, 2 CPUs of quota, 8 GiB limit. No microphones or models. Each row starts a new process and a fresh profile. This is a Qt readiness checkpoint, not a measure of physical display latency. The two experiments straddle an environment restart. Compare within a run. No warmups discarded. p95 is the maximum with six trials.

| Raw evidence | Build | Pill median / p95 s | Bar median / p95 ms | Idle CPU median % of one core | Private memory median MiB |
|---|---|---:|---:|---:|---:|
| [First run](data/package-linux.csv) | 56cb348 | 1.120 / 1.600 | 9.45 / 16.18 | 0.348 | 114.68 |
| First run | 824d9a7 | 1.225 / 1.450 | 10.53 / 13.20 | 0.527 | 114.49 |
| [Second run](data/package-optimized.csv) | 56cb348 | 0.790 / 1.780 | 6.82 / 14.08 | 0.227 | 110.03 |
| Second run | 0c5eec7 | 1.000 / 1.780 | 9.03 / 46.50 | 0.359 | 110.73 |

Run `xvfb-run -a python bench/packaged.py --before /path/to/old/jester-cli --after /path/to/new/jester-cli --hear desktop/tests/data/wake.wav desktop/tests/data/talk.wav --out trial.csv` with the same Qt and audio library settings. Six alternating pairs, three seconds of idle sampling after settling. The candidate took longer at the median in both runs. No packaged startup gain is established. In the second run one first-bar open took 46.501 ms.

[Config-only comparison](data/phase1-config-show.csv) rotated three executables, with six measured rounds after round zero, fresh directories per command and a 20-second timeout. Used `config show` on a new profile and on an existing memory preference set to false or the invalid string “invalid”. All 63 exit codes matched expectations, including rejection of the invalid profile. Total wall time includes process startup, CLI output discarded, child CPU from getrusage. Median existing-profile wall times were 720, 795 and 871 ms respectively. [The first harness attempt](data/phase1-config-usage-error.csv) omitted “show” and received usage errors on all 63 commands. Disregard its ok field, which initially accepted any nonzero status for invalid input. Those rows never reached configuration validation.

[Same-executable control](data/validator-control.csv) used the 0c5eec7 binary on one allowed CPU core. In each pair one process read the bundled schema normally, and the other used JESTER_SPEC_DIR pointing at the identical schema, forcing dynamic compilation. Use `taskset -c <one-allowed-core> python bench/validator.py --exe /path/to/jester-cli --out control.csv` with that historical build. Fresh profile with memory off, round zero warmup, twelve alternating pairs, all 26 processes succeeded. Median wall time 647.287 ms dynamic and 644.326 ms bundled. Median CPU 618.461 and 613.661 ms. The bundled variant won only six wall-time pairs. **Decision** — removed the precompilation change in f80b7b5. The complexity and generated module were unjustified given these results. Keep the normal settings validator. Startup variation remains an open performance concern. These comparisons cannot establish either the cause of the variation or a Windows regression.

## Diagnosing a fast minimize request

The [32-clip speed sweep](data/phase1-voice-sweep.csv) at 2332238 found an exact, confident first decode for the US 190 words/minute Chrome clip, followed by a non-wake result. [Paired diagnostics](data/phase1-voice-guard.csv) at 25e30bf identified a competing “stop”. The second recognizer did not have the complete shortcut in its vocabulary. The first sweep was heavily contended by other builds and ran at reduced priority. Preserve its outliers for diagnosis only.

Run `python bench/voice_sweep.py --out sweep.csv` and `python bench/voice_guard.py --out paired.csv` with the same verified Vosk model, eSpeak NG and FFmpeg as the first test. The latter uses two persistent recognizers and reverses processing order across clips for the same synthetic PCM. Variant 0 uses the earlier stop vocabulary and 1 includes exact shortcut alternatives. Two English voices, eight rates, eight phrases each, no discarded warmups, no device input or model requests. Clip 0 asks to minimize Chrome. Clips 1–3 are explicit stop requests. Clips 4–7 include negation, correction, a continuation and an ambiguous stop prefix. Only clip 0 should trigger a shortcut.

Both variants caught 48/48 explicit stops with no wrong shortcut. Clip 7 fell back to ordinary recognition rather than being interpreted as an unconditional stop. Chrome improved from 15/16 to 16/16. The only changed outcome was the US 190 clip. At b3b5bd7 this change applies to Jester's default wake name with no custom stop words. It adds no decoder or streaming pass. A close competing stop still wins. The first focused run had 222 passes and one failure for a custom wake word. Kept that grammar separate. 223 then passed including the recorded clips with and without shortcuts. Four focused checks also passed after preserving custom stop vocabularies.

[The original 160 cases](data/phase1-voice.csv) and [a repeat with the change](data/phase1-voice-retest.csv) using `python bench/windows_voice.py --out trial.csv` gave 11/12 → 12/12 correct shortcuts, zero wrong on both. The full Linux suite was active during the repeat. Median final decode was 110.77 → 143.56 ms and p95 was 200.94 → 311.15 ms. The timings are not a matched comparison. Avoiding a speech provider for a recognized request could save network time. These numbers cannot establish end-to-end laptop latency. Revert b3b5bd7 to restore the previous stop vocabulary.

[A second paired run](data/phase1-voice-guard-repeat.csv) at fb89619 repeated the 128 clips per variant without the concurrent suite. Chrome again improved from 15/16 to 16/16. Each variant recognized 48/48 explicit stops, with no incorrect shortcut. The ambiguous prefix still fell back. Across all clips, median wall time was 96.29 → 90.36 ms and nearest-rank p95 was 180.78 → 171.45 ms. Median process CPU was 95.92 → 90.28 ms. These are synthetic Linux decoder timings. They exclude utterance length, microphone, application control and any remote service.

## macOS startup measurement

Before ca074bb the process-age helper returned no reading on macOS, so the packaged benchmark flagged a missing field. It now requests the current process's birth time via proc_pidinfo. The [Apple structure and operation number](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/proc_info.h) and [command length](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/param.h) match the expected 136-byte layout. Short reads, wrong PID, missing API or invalid timestamps yield no reading. The sample ends after the Qt event checkpoint. No new startup work runs outside measurement. The pre-existing macOS memory field is peak RSS. Do not compare it with Windows private memory. Sixteen checks passed, including simulated Darwin replies and a Linux measurement. A native Mac comparison still requires separate hardware and an instrumented comparison build. Older binaries without this field remain marked incomplete.

## Integrated branch repeat

[All 360 rows](data/integration-responsiveness.csv) for v0.9.0 (56cb348) and the integrated branch (ef864ff). Six alternating pairs, isolated Linux source processes after the regression suite finished, Qt offscreen under Xvfb. Same Python 3.12.14 and two-CPU quota as above. Reproduce with `xvfb-run -a python bench/responsiveness.py --before ../jester-before --rounds 6 --out trials.csv` using the baseline checkout and the desktop environment. All rows report success. The log contained Qt offscreen warnings about raising windows. No actual screen timing, microphone, network or model invocation.

| Metric | Observations per build | Release median / p95 | Branch median / p95 |
|---|---:|---:|---:|
| Local dispatch with 200 ms discovery delay, ms | 60 | 219.95 / 245.05 | 16.33 / 19.41 |
| Completion with delay, ms | 60 | 250.67 / 294.09 | 43.71 / 51.48 |
| Process CPU with delay, ms | 60 | 50.38 / 93.54 | 43.68 / 51.26 |
| Local dispatch with tools ready, ms | 60 | 16.64 / 23.61 | 16.31 / 21.19 |
| Completion with tools ready, ms | 60 | 47.14 / 69.15 | 45.67 / 55.96 |
| Process CPU with tools ready, ms | 60 | 47.01 / 69.06 | 45.60 / 53.57 |
| Startup to ready pill, ms | 6 | 975 / 1,110 | 980 / 1,130 |
| First command bar, ms | 6 | 8.35 / 36.43 | 8.23 / 41.52 |
| Warm command bar, ms | 30 | 2.59 / 8.80 | 1.86 / 6.88 |
| Idle CPU, % of one core | 6 | 0.259 / 0.862 | 0.187 / 0.533 |
| Private memory, MiB | 6 | 93.23 / 93.36 | 93.35 / 93.55 |

The first command of each condition in each process is a warmup. All 264 simulated scrolls including warmups had exactly one action and zero model calls. The release checked discovery once per command and the branch skipped it. The 204 ms difference is specific to the controlled delay. The ready case changed little. Each UI process opens the bar once and then five more times. Sampling idle CPU follows three seconds of settling and lasts about three seconds. Nearest-rank p95 is the maximum with six observations. Startup varied widely, the first bar's p95 rose and private memory increased slightly. No startup improvement established. Retain the earlier packaged Linux regressions and the outstanding physical checks.

## Local performance profiler on feature/jester-1.0

At 4841feb choose the tray's **Performance** item or **Settings → Advanced → Open performance profiler**. Search Settings for “latency” or “profiler”. Finish a foreground task and refresh. The panel uses existing task timing records, even when task logging is off. Copy CSV exports numeric rows using fixed metric names and units. It excludes the request, history, model names, screenshots, secrets and file paths. There is no background profiler service. Sample CPU runs one five-second process measurement on request. Closing the panel cancels it.

First pill is an estimate from process start to Qt's first visible frame, including any delay waiting to show the pill. Command bar time covers open to paint. These are application observations. Desktop composition and the time pixels reached the display are unknown. A negative voice action offset means it began before the recorded speech end. First-token latency is included in model wait. The last task excludes separately billed speech recognition and other workers. Samples are not comparable to a physical Pentium microphone benchmark.

The offscreen Linux integration tests exercise first and warm painting, settings and tray entry points, data filtering, refresh and timer cancellation. 81 focused tests passed. A larger run passed 606 checks including X11 and active research. Windows and macOS require physical verification, including testing the corrected native command-bar handle used to request capture exclusion.

### Named browser search on the 1.0 branch

In Act mode try “Open Chrome and search for the latest developments in artificial intelligence” or “Open Firefox and do a search for rain today”. Explicit browser searches skip the app inventory. Desktop skips tool discovery while completing a local search. If the shortcut cannot finish, it loads the tool list once and takes a fresh observation before planning. Address-bar entry checks the named browser, including one opened during speech. Corrections such as “no wait” and “cancel that” no longer go directly into the query. They can still require interpretation by the usual command pipeline.

[Raw paired measurements](data/search-dispatch.csv). Linux Python 3.12, two CPU quota, 8 GiB limit. Run `python bench/search_dispatch.py --before ../old --out results.csv` with 4d73c21 as the old checkout. Four alternating process pairs. Sample zero per condition is warmup. Each row times Agent.run through completion in a simulated desktop with a responsive address bar, zero settle delay, optional 200 ms tool lookup and a pre-recorded launch state for early trials. All 192 trials matched the exact launch, type and submit sequence with zero model calls, zero API cost. 96 tool lookups before, zero after. No audio, real app startup, networking, or physical input measured.

| Imposed discovery delay | Already open from speech | Median ms before → after | p95 ms before → after | Median CPU ms before → after |
|---|---|---|---|---|
| None | No | 1.966 → 2.081 | 2.615 → 3.859 | 1.947 → 2.042 |
| None | Yes | 1.489 → 1.697 | 8.400 → 2.576 | 1.475 → 1.669 |
| 200 ms | No | 203.809 → 2.195 | 254.720 → 3.531 | 3.634 → 2.193 |
| 200 ms | Yes | 203.398 → 2.471 | 221.040 → 6.474 | 3.305 → 2.458 |

20 measured samples per cell. The ready medians were slightly slower. This change removes a specific wait. Windows already has a direct search shortcut when permitted. These results cannot predict a Pentium microphone or end-to-end improvement. 262 targeted Python checks passed, including blocked app cases, queued input and an early-open search with the wrong browser in front.

Search code at f8b555c. Android JVM suite passed 1,874 checks with the shared fixtures and Vosk recordings. The earlier 59 app checks preceded the Kotlin search changes.

### One encoding within a single observation

543045a passes the chooser's JPEG to the planner only for the same sanitized observation with identical format, quality and edge limit. The next observation gets new bytes. No hash lookup, cross-task image storage or change to which models get images. The previous code encoded the same screen twice when a chooser deferred to a vision planner. The PNG mismatch test still requires separate encodings.

[First comparison](data/chooser-frame.csv) and [repeat](data/chooser-frame-repeat.csv). Run python bench/shared_frame.py --before /path/to/65f8cda --out new.csv. Simulated 1920×1080 mail screen with image sending forced on, two scripted plans and one scripted chooser per task. Four alternating process pairs per comparison, four runs per process including a warmup excluded from medians. The simulated image digests matched throughout both comparisons. API cost $0.

| Trial | JPEG encodes | Median encode CPU ms | Median task CPU ms | Median task wall ms |
|---|---:|---:|---:|---:|
| First before | 3 | 274.45 | 357.80 | 361.12 |
| First after | 2 | 261.33 | 376.12 | 379.95 |
| Repeat before | 3 | 164.10 | 231.66 | 232.87 |
| Repeat after | 2 | 112.88 | 176.90 | 177.40 |

The first comparison was 5.2% slower overall and the repeat after workspace recovery was 23.8% faster. The first process pair had widely different CPU times per encode across processes. The reliable finding is one fewer compression when both requests match. There is no general end-to-end speed claim. A background run at reduced scheduling priority while other suites ran had two timing misses (0.566 s against 0.45 s and 3.127 s against 1.9 s). The 28 chooser and concurrency tests then passed at normal priority and the full focused group repeated with 147/147 passing. No time limits were relaxed.

## Early launch and repeated voice callbacks

d242cd4. Three failures reproduced in tests against 86c02c2. A final callback during the pill notification could join an unstarted worker and crash. A duplicate after a successful run and a late callback after Stop each started another task. Jester now publishes a joinable opener before the notification, checks the cancellation generation and remembers the last 64 positive sentence IDs consumed or withdrawn, without storing their text. A new utterance with the same words remains valid. This cannot catch duplicates given different IDs or undo a launch already handed to the OS. It does not prove the cause of any earlier incident on a physical laptop.

[Raw results](data/voice-replay.csv) from xvfb-run -a python bench/voice_replay.py --before /path/to/86c02c2 --out fresh.csv. Linux simulation during an Android test run. Three alternating process pairs, one warmup per process, 24 measured commands per revision. Each simulated early Chrome launch received the final “Open Chrome and search about transformer in llm” twice. Measurements include submission through worker completion, excluding the earlier launch request, audio and transcription. Zero provider calls or cost.

| Delivery | First action sequence correct | Median wall ms | p95 wall ms | Median process CPU ms |
|---|---:|---:|---:|---:|
| Original final | 24/24 | 9.826 | 36.030 | 5.781 |
| Updated final | 24/24 | 10.619 | 38.895 | 8.417 |
| Original duplicate, no extra action expected | 0/24 | 7.517 | 26.923 | 5.141 |
| Updated duplicate, no extra action expected | 24/24 | 0.0075 | 0.0097 | 0.0074 |

Normal dispatch was 0.79 ms slower at the median on this busy host. The improvement is avoiding every repeated action in the trial. 118 early speech, listener and desktop checks passed after the change.

### Repeat without Gradle

[Second run](data/voice-replay-quiet.csv) with --pairs 6 --samples 20 and the same baseline, after the Android suite finished. All 120 original and 120 updated first deliveries produced the expected actions. All 120 original replays added an action. None of the 120 updated replays did. Median first delivery went from 7.346 to 8.961 ms and p95 from 12.179 to 12.823 ms. Median repeat went from 5.315 to 0.008 ms. First delivery median process CPU went from 5.603 to 7.580 ms. These figures include scheduling and simulated task execution, and the original process ran twice as many tasks per trial. They cannot isolate the CPU cost of the ID check. No planner traffic. First delivery remains an optimization opportunity.

## Android early-launch decision

The phone recognizer used a two-second wait before checking whether its early worker had opened the app. A timeout could leave the worker free to launch the same app after normal execution started. The development change withdraws any lookup that has not yet handed off to Android at final transcription. A launch already in progress can finish within two seconds. If its outcome is still unknown the task stops with a warning. Cancellation can prevent pending dispatch but cannot recall a launch sent to Android. Recognition callbacks are scoped to their individual turn.

[Raw JVM replay](data/android-early-replay.csv) from [EarlyReplay.kt](../bench/EarlyReplay.kt). Three alternating pairs per case. The baseline models the former join and decision. The updated branch uses the actual EarlyDispatch class. The subsequent normal launch is simulated. No Android apps, audio, real provider requests or fees. Measured from the final result until the launch decision, excluding normal dispatch work.

| Case | Old median ms | New median ms | Old simulated launches in 3 runs | New launches |
|---|---:|---:|---:|---:|
| Launch complete | 0.018 | 0.026 | 3 | 3 |
| Lookup takes 100 ms | 99.97 | 0.019 | 3 | 3 |
| Lookup takes 2.2 s | 2001.56 | 0.015 | 6 | 3 |
| OS response takes 2.2 s | 2000.14 | 2004.44 | 6 | 3 |

The last case reports an uncertain outcome instead of claiming completion. Faster handoff during a pending lookup does not measure time to an actual window. Physical phone checks remain open.

### Restore an existing window on Linux X11 or macOS

Use “Jester, restore the Firefox window” by text or after transcription. Jester accepts one recognized application with an explicit window request. It refuses to pick among multiple matches and does not launch a missing application. Restoring may raise a window depending on the window manager. “Restore files” and mixed commands stay outside this shortcut. No change to the standalone MCP interface or the Windows path.

[Raw measurements](data/restore-x11.csv) with `python bench/restore_x11.py` on Linux. Openbox, Xvfb, a new Mousepad process and a temporary profile. The first cycle includes startup of the command parser. Each cycle minimizes, repeats, restores and repeats. All 44 results matched independently read X11 states on the same window. Warm medians and maxima for the remaining ten cycles in ms follow.

| Command | Median | Maximum | Repeat median | Repeat maximum |
|---|---:|---:|---:|---:|
| Minimize | 18.497 | 21.442 | 6.655 | 8.870 |
| Restore | 15.843 | 21.598 | 6.626 | 20.094 |

These are parser and native execution times. No speech, planner, focus wait, startup or cloud cost. This is a newly supported route with no prior local restore baseline. macOS checks use simulated Accessibility calls. Native Wayland window control remains unsupported.

### Installed app matching during speech

On desktop a partial command could normalize hundreds of labels again for each candidate prefix. Matching now indexes exact and simplified app names and checks partial matches only when needed. One in-memory catalogue uses the ordered installed labels as its key. A rename, reorder or edit invalidates it. No transcript, dictated query, app handle or launch decision is cached.

[Raw rounds](data/app-match.csv) and [generated comparisons](data/app-match-cases.csv). Run `python bench/app_match.py --before <checkout-of-9fa502c>` and `python bench/check_app_match.py --before <checkout-of-9fa502c>` from the new environment. Python 3.12.14 on Linux. These synthetic lists are similar in size to Start menu inventories. No Windows COM enumeration, physical microphone, model call, spend or actual launch is included. Both implementations selected Chrome exactly once in every four-update replay. The scripted audio positions were 0, 120, 250 and 500 ms. Times below measure CPU work and scheduling by wall clock, without waiting between those simulated offsets. Eleven warm alternating rounds follow one cold round per case. All 10,000 generated comparisons agreed across 500 catalogues.

| Labels | Warm prefix before / after (ms) | Cold prefix before / after (ms) | Warm “chrome” before / after (ms) | Additional retained bytes |
|---:|---:|---:|---:|---:|
| 100 | 5.123 / 0.068 | 5.103 / 1.546 | 1.213 / 0.006 | 32,786 |
| 500 | 28.277 / 0.099 | 31.872 / 6.669 | 6.767 / 0.014 | 167,930 |
| 1,000 | 57.044 / 0.078 | 51.914 / 7.343 | 12.956 / 0.014 | 344,522 |

Warm values are medians. The single cold miss at 500 names took 11.60 ms versus 6.90 ms before. Index construction can also cost more than an exact hit near the beginning of a list. Memory is net traced Python allocation after one match, excluding the labels the caller already owns. Actual process memory and Pentium results still need measurement.

### Android app matching during speech

c0449b9 remembers the last whole-app match for the current sentence. Changing the candidate forces another lookup. The per-turn decision retains the existing ambiguity and duplicate checks.

[Raw candidate timings](data/android-match-candidate.csv) from [AppMatch.java](../bench/AppMatch.java). Linux, Java 21, two virtual CPUs, 256 MiB JVM heap. Four paired runs with alternating order, 31 trials per size and version. Drop rounds 0–5 for the warm comparison, leaving 100 samples. Each trial creates a matcher, then feeds four partials with simulated times 0, 120, 250 and 500 ms. Each returned Chrome exactly once at the simulated 120 ms mark. Wall time includes scheduling. No model calls or charges.

| Installed labels | Before median / p95 ms | After median / p95 ms |
|---:|---:|---:|
| 100 | 8.441 / 16.040 | 2.478 / 6.971 |
| 500 | 11.826 / 25.272 | 5.690 / 10.543 |
| 1,000 | 15.150 / 36.072 | 9.777 / 20.645 |

Run `java -XX:ActiveProcessorCount=2 -Xmx256m -cp "agent.jar:kotlin-stdlib.jar" bench/AppMatch.java before` with the 2c0369b agent JAR, then repeat with c0449b9 and the label `after`. Use the same JDK and Kotlin 2.2.0 standard library. Pair and order are added to the collected rows. The p95 is nearest rank. These are synthetic transcript decisions on a Linux JVM. Microphone, speech recognition, Android runtime and app startup need separate phone testing.

A discarded full index slowed the 1,000-label median from 21.572 to 28.481 ms [under build load](data/android-match.csv). On a [quieter repeat](data/android-match-quiet.csv) its median went from 16.088 to 17.157 ms and p95 from 25.328 to 31.691 ms. Compare each approach with its own baseline.

### The 36-second start on a Mac

The Mac build has failed its 12-second start limit since v0.11.0 made that start measurable. 209d273 adds the time of each part of the start to `jester measure`, and a list of what every thread is doing when a start takes over ten seconds. On GitHub's Apple silicon runner at 72b5a3d that said: 36.44 s from the click to the pill, of which 35.87 s creating the app, stopped in `socket.getfqdn`. Python's `HTTPServer` asks the network for the computer's own name when it opens a port, here the one for the browser extension. Nothing uses the answer.

bd389c4 opens the port without asking. A computer whose network answers at once lost nothing before; one whose network doesn't answer waited for it on every start, on any system. A test fails if the start looks up a name again.

| Apple silicon runner, packaged app | Before, 72b5a3d | After, c0a5562 |
|---|---:|---:|
| Start, first run | 36.44 s | 1.45 s |
| Start, second run | 36.28 s | 1.03 s |

One build each, in Qt's offscreen mode, not on a Mac somebody uses. Both starts after the change are under the 1.5 s goal, the first one barely.

### Everyday orders that are one key press

c0a5562 adds new tab, next and previous tab, reopen a closed tab, reload, volume up and down, next and previous track, in English, Hindi and Hinglish. One list for both cores, [spec/shortcuts.json](../spec/shortcuts.json), with 45 shared cases. The keys go through the same gate, Stop and blocked apps as a model's. Browser orders read the screen first and run only when a browser is in front.

Before this, `open a new tab` and `naya tab kholo` looked for an app called "a new tab", and the others each cost a model call.

[24 orders in a real Chromium](data/phase1-shortcuts.csv) on Linux, Xvfb and Openbox, four rounds of six: 24 right by the browser's own account (tab count, tab in front, page loads), zero model calls. Median 116 ms from the words to the key press, p95 156 ms, with reading the screen. Median 636 ms to the end of the task, which includes the wait to see what the key did. This misses the goal of 50 ms for local dispatch: reading the browser's screen is most of it. No speech recognition is in these numbers.

**be61f53 doesn't read the screen for a browser order.** It asks the system which window gets the keys, which is not always the one on top: that can be Jester's own command bar, or a minimised window. While the command bar closes it waits up to 0.25 s. The screen is read as before with blocked apps (a page's address can block it), where the system can't say (Wayland), after an error, and when you said something meanwhile. It no longer waits to see what the key did; that never changed what was reported.

| Same six orders, same browser, Linux | Right | Words to key press, median | p95 | Worst | Whole task, median |
|---|---|---|---|---|---|
| Before, reading the screen, c0a5562 | 24/24 | 116 ms | 156 ms | 176 ms | 636 ms |
| [Straight to the task](data/phase1-shortcuts-keyboard.csv), be61f53 | 30/30 | 4 ms | 5 ms | 16 ms | 7 ms |
| [Through the command bar of the whole app](data/phase1-shortcuts-bar.csv), be61f53 | 30/30 | 33 ms | 44 ms | 60 ms | 50 ms |

The first two rows compare like with like. The third has the bar closing and the browser getting the keyboard back in it, and was not measured before the change. Zero model calls in all of them. The goal of 50 ms is met here in the median and at p95, not in every single one.

`go back` on a Mac pressed Option+Left, which only moves the cursor by a word. Now it is Cmd+[, and only in a browser: in an editor that moves a line of code to the left. In other Mac programs the model is asked, so there it now costs a call. Said during a task it goes to the task.

A task that was cut off and goes on later doesn't press such a key again by itself.

Run `python bench/shortcuts.py --browser /path/to/chromium --out timings.csv` on a display of its own; it presses real keys. `--bar` gives the orders through the command bar.

Open: Windows and Mac timings, and the new look at the window with the keyboard on a real Windows PC or Mac; `go back` in a real Mac browser, above all with a keyboard that has no `[` key of its own; whether the volume and media keys reach a player on real computers (only the key presses themselves are tested).

### Everyday orders by voice, without sending the sound

With hands-free on and an online speech model, "Jester, new tab" used to be sent away as sound, come back as text, and only then be known as [one key press](#everyday-orders-that-are-one-key-press). Now a small recogniser on the computer listens for twelve such orders. When it is sure that one of them is the whole sentence, nothing is sent. The word lists are in [spec/wake.json](../spec/wake.json).

It is meant to give up rather than guess:

- Only orders that do no harm when heard wrongly. `reload the page` and `go back` can lose what you typed, and `previous tab` was heard for "previous step", so they wait for the full text.
- The recogniser must tell each order from the same order with one word changed for one that sounds like it (36 for each word, picked by [near_words.py](../bench/near_words.py) from a pronunciation dictionary). The order has to be clearly ahead of all of them.
- The recogniser for the wake word has a say too: a "don't", "and" or "wait" in it ends the matter.
- Only in Act mode, in English, right after "Jester", in up to 4 seconds of sound, and while no task runs. Not with hold-to-talk, and not in the follow-up time without "Jester".

All the sound came from speech programs. The neural voices are made from recordings of many people, but no person has tried this. "Wrong" is any order carried out that wasn't said.

| Speech | Orders understood here | Wrong |
|---|---:|---:|
| First version, robotic voices it had not been made with | 89/120 | 78 in 864 clips |
| Rules as they are now, [other robotic voices](data/phase1-orders-voice.csv) | 39/108 | 5 in 1,449 |
| Neural voices of 40 people | 307/480 | 4 in 1,920 |
| 40 others | 304/480 | 10 in 1,920 |
| "next song" repaired, [40 others](data/phase1-orders-voice-people.csv) | 336/480 | 5 in 1,920 |

The first version took "load the page" for a reload and "call back" for going back. That is why the risky orders are gone and the words that sound alike came in. In the first 40 people "turn off the volume" was once heard as "turn up the volume"; it now knows that sentence too. "next song" was understood once in 40 times, then not at all in the next 40, because said in one go it is the same sound as "neck song", which was one of the words to tell it from. Without that it works in 31 of 40.

The mistakes in the last row are "volume app" for "volume up" (2), "reopen the clothes tab" for "reopen the closed tab" (2) and "new job" for "new tab" (1). They do happen; that is why every order must be harmless. The last row is the one to go by: none of its voices had been heard before.

How well it works depends on the voice: 3 to 12 of the 12 orders in the last 40 people. `turn up the volume` was understood by all 40, `scroll up` from 13. After a miss the sentence is sent as before, some 60 ms later.

| End of speech to the command, [whole listener at the speed of speech](data/phase1-orders-voice-live.csv) | Orders | Median | p95 |
|---|---:|---:|---:|
| Understood here | 60 | 832 ms | 897 ms |
| Sent, with a stand-in for the speech service that answers at once | 36 | 824 ms | 911 ms |

700 ms of this is the pause that tells Jester you have finished. What is gained is the whole time the speech service takes, which the second row leaves out, and that nothing leaves the computer.

**Tuned after 0.12.0:** once the sentence can only be one of these orders, Jester waits for a shorter pause. [Before and after](data/tune-orders-voice.csv) with the same synthetic voices, end of speech to the action: median 807 → 420 ms, p95 868 → 421, longest 875 → 796; understood here 32 → 35 of 48; wrong 5 → 3 of 64. So on this Linux computer the goal of 500 ms is met for these twelve orders, though not every single time. It says nothing about other sentences, a real microphone or a slow PC.

**Fewer wrong orders, for 0.13.** "New job" was taken for "new tab": the recogniser only knows the words it is given, and "job" wasn't one of them. With five more words, the same 1,288 clips of 28 synthetic voices, heard by both ([raw](data/wake-look-alikes-0.13.csv)): of 402 sentences like "open a new job" 37 set off "new tab" before, none after; of 550 other sentences two did, before and after ("reopen the clothes tab", "tone down the volume"); of 336 orders 248 were understood here before, 247 after. Also tried: asking for a clearer lead over the second guess, which removed no wrong order and would have lost right ones. About a quarter of the orders still go to your speech model, which costs its time and nothing else. "New tap" can't be told from "new tab" by sound. The pauses were not shortened.

**Which speech model.** 40 short commands per model, synthetic voices ([raw](data/tune-speech-commands.csv), [other people](data/tune-speech-people.csv)): gemini-2.5-flash-lite wrote down only the name and lost the command in 14 of 40 (median 1,111 ms), gemini-3.1-flash-lite in none (846 ms). The newer one now comes first. inworld-stt-1.5 also lost none and took 436 ms, but it is another company, so it stays your choice.

Listening for the orders costs 0.5 to 0.8 MB of memory, and nothing while you don't say Jester's name. The last look at a sentence for Jester takes about twice as long, median 69 → 132 ms with four of them at once on four cores. Waking and stopping were the same with and without the orders in all 1,920 clips of the last row, and different in 1 of 1,449 with the robotic voices; the detector without the orders also disagreed with itself, in 8 of 2,144.

Run `python bench/orders_voice.py --compare`; `--piper` adds the neural voices and `--live 8` the times.

Open: a real person, a real microphone, a noisy room, accents and a slow Windows PC; other languages; Android.

### Your words while you speak, and opening too soon

New in 0.12.0.

**Your words.** After "Jester", or while you hold the talk key, the pill shows what this computer has heard so far. The text corrects itself as you go
on, and the finished sentence from your speech model replaces it. Only that finished sentence decides what is done. No sound is sent for it.
Setting: **Show your words while you speak** (Voice, Talking). It needs the 41 MB of files from Setup, Voice, and stays off where early opening
is off to spare the processor (Pentium, Celeron, under 1 GiB free).

Tried on 31 December 2026 with three sentences in synthetic voices, fed at the speed of speech into the real recogniser: 7 to 12 updates in
2.2 to 3.9 seconds. The small model mishears: "find three dentists in Pune" was shown as "sign three dentists and pool and". It is a
sign that you are being heard, not a transcript to check. No real voice was used, and only English works.

**Opened too soon.** "Jester, open Chrome and, no wait, open Firefox": Chrome is already opening when you change your mind. Jester now takes that back before
it goes on. A window that came up new is asked to close, as its own X would; if Chrome was open before, you only go back to the window you were
in. It leaves everything alone, and says so, when you went on in another window, when more than one window came up, when the program wants to
ask you something first, or after 30 seconds.

Checked with stand-ins and with real windows on X11 (openbox, xterm). On Windows the same steps are written and were not run on a real screen.
On a Mac Jester can't tell windows apart this way, so the app stays open and you are told.

### A screen that hasn't changed is read once

New in 0.12.0. Each look at the screen takes a picture and asks the program in front for its buttons and texts. The picture
is still taken every time. The list of buttons is used again only if all of this holds: the picture is the same to the last pixel, the same
window has the keyboard, neither you nor Jester used the mouse or keyboard, and the list is under 8 seconds old. A list also has to be
complete first: it was read twice with the same result, or after the picture stood still for 1.5 seconds. Any action, a new task or
a system that can't say which window has the keyboard means that it is read again.

This helps where Jester looks several times without doing anything: checking that a task is done, looking once more after a click that changed
nothing, waiting for you. In an ordinary step it saves nothing, because the screen changes. The rules are tested one by one with stand-ins,
in the order of Linux and of Windows. No time was measured yet. A blinking cursor counts as a change.

Connections to your providers were already kept for a minute and opened while you speak, and loading the app list, the window reader, the rules,
schedules and the update check already waits until the window is up, so nothing was added there.

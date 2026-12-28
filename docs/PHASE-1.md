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

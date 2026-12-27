# Jester Swarm benchmark on live museum websites

On 27 December 2026, Jester answered two Friday closing-time questions in **7.104 seconds median**
across five consecutive runs on Linux. Both answers matched the museums’ pages in all five runs.
That time covers the two browser lookups together. The stopwatch started after the initial planning.

[All 21 attempts (CSV)](data/swarm-2026-12-27.csv) · [Setup, voice commands and recordings](BACKGROUND.md#parallel-tasks) · [Other benchmarks](RESULTS.md)

## What did Jester do?

Each attempt started with one **Parallel Tasks** lookup in a background tab. After it finished, **Swarm**
started two independent lookups together. We checked the requested facts against the text rendered
in Chromium during each attempt. These are the answers on the test dates. Check the venues for exceptions.

| Task | Official page | Fact checked | Timed in the pair? |
|---|---|---|---|
| Single background task | [The Met](https://www.metmuseum.org/plan-your-visit) | Standard adult general admission, $30 | No |
| Swarm task 1 | [British Museum](https://www.britishmuseum.org/visit) | Usual Friday closing time, 20:30 | Yes |
| Swarm task 2 | [National Gallery](https://www.nationalgallery.org.uk/visiting/plan-your-visit) | Usual Friday closing time, 21:00 | Yes |

## Five runs on the source merged in PR 19

We tested [cda6aa4](https://github.com/Projectmonetspace/Jester/commit/cda6aa458a2a79c9d8999d192b5abb9f4f22a485).
Its file tree matches [the merge](https://github.com/Projectmonetspace/Jester/commit/6f075b02e9f88a5d827e70da38b092d6ddb91022).
These controls shipped in [Jester 0.8.0](https://github.com/Projectmonetspace/Jester/releases/tag/v0.8.0). The measurements used the pre-release source.

| Attempt | Seconds for both Swarm tasks | Facts matched including The Met |
|---|---:|---:|
| 17 | 8.271 | 3/3 |
| 18 | 6.982 | 3/3 |
| 19 | 7.092 | 3/3 |
| 20 | 7.104 | 3/3 |
| 21 | 7.919 | 3/3 |

Both tabs requested their pages before either request finished in every run. Jester read the pages without
clicking or scrolling and reported no screen verification warnings in these five runs.

## What failed during development?

The [CSV](data/swarm-2026-12-27.csv) includes earlier builds from 26–27 December. Across those builds and
the final five runs, **20 of 21 attempts** returned all three facts, with **62 of 63 facts** matched.
On attempt 11, the British Museum task stopped after five consecutive failed steps. Attempt 16 was its retry.
We kept both rows. Seven earlier answers included a screen verification warning even though the requested
facts matched the pages. The builds changed during testing, so the combined count describes the test history.

## How we measured

- We ran Jester on Linux X11 with Chromium, the Jester extension and DeepSeek through OpenRouter
  (`deepseek/deepseek-v4.1-flash-1214`). The harness sent text through the Android app’s Kotlin voice-command
  and pairing code on a JVM over a local encrypted connection. We used neither a microphone nor a physical phone.
- The test host had a two-CPU quota. We lowered the minimum from four to two in the test process only.
  The normal hardware checks are unchanged. These runs cannot establish performance on a Pentium or on Windows.
- For each row, subtract the timestamp of the first Swarm `browser.open` request from the timestamp of
  the last desktop result. This excludes startup, speech, the single lookup, planning before that request
  and delivery back to the phone. Sort the final five durations and take the middle one.
- The same two pages were used repeatedly. We did not time a serial control. Model latency, network conditions
  and page layout can change the result. This small internal test measures one workflow.
- The [two recordings](BACKGROUND.md#parallel-tasks) show separate demonstration runs. The CSV contains
  timings and checks from the benchmark, without private browser or model logs.

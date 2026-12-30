# Orchestrator for web research

In Jester 0.9.0, automatic research is optional. Ask naturally by voice or text.
A local English rule looks for a research question, multiple subjects and a public fact like pricing,
hours, features or weather. It skips obvious private or mixed action requests. This heuristic can
misclassify a request. Disable automatic research to prevent delegation. Unsupported hardware,
an unavailable browser and unrecognized requests keep the usual task routing.
The explicit “orchestrate” command is still available when enabled.
If you already know the two tasks you want, [Swarm](BACKGROUND.md#parallel-tasks) can return both answers directly.

## Run a comparison

1. Use Act mode and Stay ready on Windows, macOS or Linux. Pair the browser extension in Chrome or Edge.
2. Open **Tools → Parallel tasks**. Enable **Allow Swarm on request**, then **Allow automatic Orchestrator research**.
3. Give a goal in the research box or say “Jester, compare Friday closing times at the British Museum and the National Gallery.”
4. Say “swarm status” to check progress. On desktop, “orchestrator results” recalls the most recent local report until the next research job or restart.

[Paired Android](ANDROID.md#parallel-tasks-and-swarm) can also start research, check progress and stop work on the computer.
Use the updated build at both ends. A phone can only stop workers belonging to a job it submitted.

| Input | How it runs |
|---|---|
| One research goal | A coordinator asks the planner for two or three independent lookups. It compares the reports after the workers finish. |
| A single comparison question with two or three clearly separated page addresses | A local parser can assign the pages, saving the planning call. The coordinator still compares the reports. |
| `orchestrate: check the Louvre admission price \| check the Prado admission price` | Jester runs the supplied lookups and lists the answers in order, skipping both coordinator calls. |
| An ordinary window command | The usual local command path. No coordinator, hardware probe or worker starts for this command. |

Use “stop task one”, “stop task two” or “stop task three” to stop one worker. “Stop swarm” and “stop orchestrator”
stop the group. Esc twice or “stop everything” also stops foreground tasks and clears the queue. A request already
sent to a provider may still be billed.

## Limits and privacy

- This version requires 8 logical processors, 15.5 GiB usable RAM and 6 GiB currently available. It stays disabled
  on Pentium, Celeron and unidentified hardware. These are conservative starting thresholds. Local models and
  heavy pages can still slow down a supported machine. The app checks again before starting the workers.
- Only one research group runs at a time. Each worker uses its own tab in your connected browser profile.
  Tabs share sign-ins. Workers can navigate, read and scroll. They cannot click, type, submit forms, control
  your desktop, write files, call MCP servers or delegate more work. Visiting a site still sends a normal web request.
- The coordinator has no tools. It sees the goal and the reports sent for comparison. Workers receive individual
  assignments and page observations. Choose models you trust with this information. Approval prompts use the
  existing serial approval flow. Research workers disable saved skills and personal memory recall.
- The group shares your task and daily spending limits. The coordinator can add two model calls, and each
  worker can take multiple steps. Each worker uses the configured step limit, and the group has one time limit.
  No coordinator runs while idle.
- Worker reports need a nonempty page read. A failed, unverified or stopped worker yields a partial report
  instead of a synthesized comparison. The host labels show which sites were read. Check the facts yourself
  before relying on them. Page reads alone cannot guarantee an accurate answer.

By default the coordinator and the researchers use your planner chain. To override either, use the advanced
model settings or set `coordinator_model` and `research_model` under `[browser]` in `config.toml`.
Each takes a configured `provider:model` reference. Leave either empty to inherit the planner chain.

The 1.0 branch adds **Tools → Parallel tasks → Research models**. Choose a primary per role and optionally authorize a faster alternative. The advanced settings are `research_alternate` and `coordinator_alternate`. [Selection criteria and measurements](PHASE-2.md#choosing-models-from-saved-speed-tests).

## Automatic routing check

In six separate runs without a command prefix, Jester read both pages and returned both expected times every time. Median time was 8.08 seconds with named pages and 10.44 seconds with planning (three runs each). We submitted the two questions below directly at `8f50db6`, with the same isolated Linux setup.
The named comparison used three calls per trial and the planned question used six. These are separate
runs without a paired baseline. Network and provider latency can vary.
After the manual Swarm parsing fix at `813e263`, all six repeat trials also passed. Medians were 9.29 seconds for named pages and 10.98 seconds for planned research. These unpaired trials show how much live timings can vary.
[All twelve measurements](data/automatic-2026-12-28.csv)

## Before and after

[Web timings including development runs (CSV)](data/orchestrator-web-2026-12-28.csv) · [Local timings (CSV)](data/orchestrator-local-2026-12-28.csv)

On 28 December 2026 we tested one Jester background agent at `0aa6b00` against the Orchestrator at
`4dbaa08`. We used the same question in each pair, changing only the command prefix from
`in the background,` to `orchestrate:`. Each trial used a fresh Chromium profile with the Jester
extension connected to a desktop session. We alternated which version went first in each pair.

Both versions used OpenRouter's `deepseek/deepseek-v4.1-flash-1214`, with six steps per agent, a one-minute
limit and a $0.05 task cap. Browser navigation was restricted by the test harness to these two public sites.
The test machine ran Linux with a two-CPU quota and an 8 GiB memory limit. The harness simulated an eligible
computer for this experiment only. These measurements cannot establish a safe minimum hardware specification.

Timing ran from submitting text to the end of background work. It included page loads and model calls,
excluding app startup, browser pairing, speech recognition and spoken playback. The test used simulated
desktop input and display. It checked completion, page reads and whether the answer contained both venue
names and both expected times (20:30 and 21:00). It did not grade every statement in the answers.

### Two named pages

> Compare usual Friday closing times at the British Museum https://www.britishmuseum.org/visit and the National Gallery https://www.nationalgallery.org.uk/visiting/plan-your-visit. Give both names and times in 24-hour format.

The local parser assigned one page to each worker. They opened and read the pages through the usual tool
checks before requesting model answers. The coordinator then compared the reports. In development, one of
five earlier attempts was incomplete because a worker opened a page without reading it. Jester withheld the
comparison. The initial read addresses that failure for this command format.

| Seconds | Pair 1 | Pair 2 | Pair 3 | Pair 4 | Pair 5 | Median |
|---|---:|---:|---:|---:|---:|---:|
| One agent | 9.805 | 13.362 | 12.518 | 11.214 | 10.540 | 11.214 |
| Orchestrator | 7.334 | 7.352 | 6.728 | 6.603 | 6.730 | 6.730 |

The median fell by **40%**. All ten final answers contained both names and times. The single agent made
4–6 model requests per run and read just one page in pair 1. All five Orchestrator runs read both pages
and made three model requests each.

### A question requiring a plan

> Which closes later on a normal Friday, the British Museum (https://www.britishmuseum.org/visit) or National Gallery (https://www.nationalgallery.org.uk/visiting/plan-your-visit)? Include both closing times in 24-hour format.

The coordinator made a plan, the workers researched in parallel, and the coordinator combined their
answers. If a research batch ends with an allowed, successful page open, Jester can append one read in
that same batch. The usual step and batch limits apply. If the model already requested a read, Jester
doesn't add a second one.

| Seconds | Pair 1 | Pair 2 | Pair 3 | Pair 4 | Pair 5 | Median |
|---|---:|---:|---:|---:|---:|---:|
| One agent | 11.227 | 9.433 | 12.685 | 8.529 | 11.118 | 11.118 |
| Orchestrator | 9.831 | 8.154 | 8.080 | 8.853 | 8.321 | 8.321 |

The median fell by **25%**. All answers contained both names and times. One single-agent run (pair 4)
only read one page. Its time is included. All five Orchestrator runs read both pages. They each made
six model requests, compared with four to six for the single agent. Parallel work can cost more.

Before batching, the Orchestrator took 10.948 s versus 10.371 s for the single agent on this question
and made 8–10 requests per run. Expect variation with page complexity, network conditions and the
model. These small samples compare one agent to coordinated research. They don't establish a speed
advantage over manually splitting work in Swarm.

### Ordinary desktop commands

We also checked the desktop paths at `0aa6b00` and `1c70510`, before the change to batch browser reads.
For “Jester, minimize Chrome” we passed a transcript to the hands-free handler and waited for completion
using simulated Windows APIs on Linux. Each version ran five batches of 50 timed commands after five
warm-ups per batch. The median of batch medians was **3.594 ms before and 3.550 ms after**. The difference
is too small to call a speedup. Neither version called a model or ran a hardware check in this test.

In five separate Linux processes per version, `jester measure --idle 3` with Qt offscreen reported median
time to the pill of 1.24 s before and 0.85 s after. Median private memory was 92.8 and 93.7 MiB, respectively,
and idle CPU was 0.34% and 0.37% of one core. This short source-build test had variable startup times.
It excluded the microphone and hotkeys. It cannot predict Windows portable startup or performance on a Pentium.

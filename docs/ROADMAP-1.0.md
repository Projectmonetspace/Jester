# Jester 1.0 delivery register

User request of 2026-12-29 after trying v0.10.0. This supersedes the narrower build plan as the scope. Start with external agent integration. Keep building across phases without waiting for prompts. After any interruption read this file, BUILD-STATUS.md and /workspace/JESTER_HANDOFF.md, check git status and outstanding tests. Branch feature/jester-1.0 starts at 59db32a. Keep release actions separate.

**Completion rule** — Every unchecked row remains open. An evaluation, CLI prototype, setting with no backend, development fixture or untested package does not establish delivery. For each item record its user entry point, implementation, reproducible acceptance test, evidence and platform limitations. Preserve negative results and raw timings. No credentials, user recordings, private data or screenshots in measurements. Require physical approval for sensitive operations regardless of caller. Keep advanced work opt-in, explain unsupported options, and measure disabled overhead.

## 6. External agents first

v0.10.0 has Tools → Connections for using other servers and a separate command-line MCP server. Its optional control mode only requests minimization of five named apps. No external-agent setup UI in that version.

- [ ] 6A. Discoverable Tools and Settings navigation. Show direction, per-client setup, exact executable and permissions, copyable configuration, connection test, revocation and useful errors. Exercise packaged Windows, Linux and Mac paths.
- [ ] 6B. Authenticated local MCP sessions with scoped task submission, status, cancellation, expiry, approvals, budget and no ambient network access. Prove denial, stale approvals, cross-client isolation and stop behavior.
- [ ] 6C. Launch an app, inspect UI, click through a workflow, perform desktop tests, share a user-reviewed screenshot and return structured results. Respect blocked apps and prevent secret leakage. Exercise a real app from an MCP client.
- [ ] 6D. Test Android via a paired device with its own consent. Verify actual interoperability with Claude Code, Codex, Cursor, OpenCode, OpenClaw and custom clients individually. Separate config examples from verified clients.

## 1. Instant response

- [ ] 1A. Expand deterministic local commands. Streaming STT with partial revisions, reversible early execution and exactly-once reconciliation. Say “open Chrome and search for the latest developments in artificial intelligence”. Observe early launch, zero planner calls, correct final search and no duplicates. Test negations, corrections, denied apps, cancellation and ordinary fallback.
- [ ] 1B. Invalidate cached screen context when it changes. Profile and move measured bottlenecks into native OS APIs or Rust where justified. Reuse provider connections. Defer optional startup work. Measure cold, warm and first use together.
- [ ] 1C. Expose a latency profiler. On Pentium and modern hardware measure local post-transcript dispatch <50 ms, visible pill response <100 ms, warm bar <50 ms, supported speech end to action <500 ms, cold launch to visible pill <1.5 s and idle <1% of a core. Report misses, p50/p95, RAM, CPU, model calls, spend and hardware. These are goals.

## 2. Intelligent orchestration

- [ ] 2A. Local, single and coordinated paths without a prefix. Classify unseen multilingual requests, dependencies and uncertainty beyond phrase lists. Estimate latency, memory and cost versus serial work. Select roles, worker count and model per worker. Validate misses and false launches independently.
- [ ] 2B. Execute bounded research, official website checks, verification, deduplication and approved document production with shared evidence and cancellation. Test 100 Pune dental clinics, public business contacts, source attribution and Excel readback. Respect site restrictions. Flag shortfalls and duplicates explicitly.

## 3. Parallel desktop

- [ ] 3A. Independent per-app queues, scoped background keyboard and accessibility, separate browser sessions where supported, stale target and write conflict checks, one physical input owner, automatic pause on user intervention, shared results and dependencies.
- [ ] 3B. Virtual cursor indicators and expandable pill task manager. Show active count, per-task progress, application, model, spending, findings, pause/resume, cancel and global controls. Test simultaneous Chrome research, Firefox news and Excel expense work, including interruption and focus safety.

## 4. Adaptive hardware

- [ ] 4A. Auto-detect and expose Economy, Balanced, Performance and Workstation with manual downshift and reasons. Evaluate starting tiers Pentium/4 GB, four cores/8 GB, eight threads/16 GB, twelve threads/32 GB. Preserve ordinary local and cloud commands on all tiers. Gate extra browser and desktop workers, speculative speech, continuous vision, local model size and verification on evidence.
- [ ] 4B. Lightweight active sampling of RAM, CPU, GPU/VRAM, battery, responsiveness, queued work, network and model latency. Reduce concurrency and queue work under pressure, recover without oscillation, preserve approvals. No disabled-feature listeners or idle polling.

## 5. Setup and distribution

- [ ] 5A. First-run paths for free providers, supported authorized subscriptions, local private AI, own key and own server. Recommend and test configurations, explain data destinations and fallback, compare measured model speed and cost inside Settings.
- [ ] 5B. One-click verified local model download, hardware-aware recommendations, inference readiness, recovery, offline operation and explicit provider fallback consent.
- [ ] 5C. Signed Windows and macOS installers, authentic automatic updates, rollback, upgrades preserving credentials and preferences. Verify installed packages and tampered-update rejection. Requires real signing identities.

## 7. Optional personal intelligence

- [ ] 7A. Owner voice preference with opt-in enrollment and deletion, no authorization by voice. Camera understanding with per-use consent and visible stop.
- [ ] 7B. Morning briefings, calendar preparation, location and notification triggers. Independent grants, revocation, lock-screen and battery tests.
- [ ] 7C. Shared conversation history, reviewable workflow learning and proactive suggestions. User-controlled scope, retention, export and cross-device deletion. Never execute a learned action without permission.
- [ ] 7D. Download compatible offline Android models and run on-device inference. Verify offline, thermal, memory and battery behavior and clear local model/data removal.

## Where it stands, 2026-12-31

Every item now has a working first version on the branch. None is ticked: each still lacks the proof in the last column. Next comes tuning, as asked on 2026-12-31.

| | Built | Still to be shown |
|---|---|---|
| 6A–6D | External agents: setup, sessions, approvals, desktop checks, paired phone. Claude Code, Codex, OpenCode, Cursor, OpenClaw and the Python SDK connect on Linux | The packaged Windows and Mac apps, tasks from the models inside Cursor and OpenClaw (OpenCode's own did one), a physical phone |
| 1A–1C | Local orders, words while you speak, early opening that is taken back, one read per unchanged screen, `jester measure` | Windows, Mac and Pentium timings, a real microphone, a phone; whether the goals are met there |
| 2A–2B | Any request split into tasks with dependencies; business lists checked on their own websites | Whether splitting saves time: on small look-ups it doesn't. 60 of 60 in London confirmed; Pune ended at 88 of 100, 8 confirmed |
| 3A–3B | Several tasks side by side with one owner of the screen, markers, task list | Real Windows programs side by side |
| 4A–4B | Hardware profiles, load of processor, memory, graphics and network | The limits on other hardware than one Linux computer, and with a graphics card |
| 5A–5B | Sign-in with OpenRouter and a ChatGPT plan, consent before another company, local models | A real sign-in, local models of 8B and 30B, any with a graphics card |
| 5C | Updates that are proven, tried, installed and taken back | Signing identities (not bought), an update between two published versions |
| 7A | Prefer my voice (computer), photo questions (phone) | A real microphone, another day, other languages |
| 7B | Briefing by itself, places, notifications | A real phone, its battery, the private calendar link of a real account |
| 7C | History on both devices, suggested workflows | Two real devices |
| 7D | A model on the phone, for questions and simple steps | A real phone: speed, heat, battery |

## Progress and next action

- Tuning, first round through all phases, 2026-12-31: what was measured, found and fixed is in [BUILD-STATUS.md](BUILD-STATUS.md#tuning-first-round) with the raw data. Next: the checks that need real devices and accounts.
- 7D: [built](PHASE-7.md#a-model-on-the-phone-itself), nothing used until chosen. Real Gemma 4 E2B through the Kotlin code on Linux. Open: a physical phone.
- 5C: [updates that are proven, tried, swapped in and taken back](PHASE-5.md#updates-that-are-checked-installed-and-taken-back) are built. Open: signing identities, and a click-through between two published versions.
- 6D: [Cursor and OpenClaw](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#cursor-and-openclaw) connect as real clients. Open: tasks from their models, and a physical phone.
- 5A–5B: [sign-in with OpenRouter and a ChatGPT plan, consent before another company, larger local models](PHASE-5.md#signing-in-and-asking-before-another-company-gets-the-work) are built. Open: a real sign-in, a real run of the larger models. A Claude plan can't be offered.

Baseline release v0.10.0. Earlier results in PHASE-CHECKS.md remain evidence only for their tested scope. First checkpoint is 6A and 6B. Revisit every open line before sign-off.

- 6A–6D partial, through f0b55ba. [Resident setup, trust boundaries, client tests and raw runs](PHASE-6.md). Tools and Settings now expose External agents in source. Linux Codex discovery and cancellation and SDK-driven XTerm launch and screenshot passed. Client identity, packaged paths, click workflow, broader clients and phone verification still open. Next implement 3B while keeping the remaining checks open.
- 3B partial through 3bd0a13. [Active tasks](PHASE-3-4.md) in the pill, tray and Tools shows worker state, usage and team findings. No independent virtual cursors yet. See BUILD-STATUS.md for test retries. 4A and 4B next.
- 4A–4B partial. [Hardware profiles and active research](PHASE-3-4.md) through 90bcfe9. UI and runtime enforce profile limits. Research can defer readers when under load. Workstation retains the same upper cap as Performance pending measured justification. Next 1C local performance profiler and X11 reliability checks.
- 1C partial at 4841feb. [On-demand profiler](PHASE-1.md) includes numeric CSV, first frame, speech timeline, foreground usage and process CPU. Tests in desktop/tests/test_performance.py. Next 6D paired Android requests.
- 6D partial at 69476a8. [Paired Android tasks](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#paired-android-tasks) use a live two-step phone grant. Simulated Android with the Python peer passed. Physical checks remain open.
- 1A partial at f8b555c. [Named browser checks and lookup measurements](PHASE-1.md#named-browser-search-on-the-10-branch). Cold app launch and partial speech on hardware remain open.
- 6C partial. [Mousepad](PHASE-6.md#native-app-workflow) through 5b7859b exercised launch, inspect, two verified tab transitions, screenshot and cancellation. Windows and macOS app runs and human approvals remain open.
- 5A partial at 5e6e7c2. [Setup guide](PHASE-5.md#first-run-desktop-guide) opens in Providers. No supported subscription sign-in yet.
- 5B partial. [Pinned local installation and CPU trials](PHASE-5.md#guided-local-ollama-setup-on-the-10-branch), 83aa5f3 and a8492ee. Offline 1.7B checked, 4B and physical machines pending.
- 6A partial. [Linux packaged relay check](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#linux-packaged-relay-check) passed on 7faa56a with test-environment dependencies.
- 3A/B partial. [Virtual cursors and takeover](PHASE-3-4.md#virtual-cursors-and-takeover) through 8fb5022. Desktop task markers and Windows process-scoped pause need physical testing.
- 7C partial, d100226. [Opt-in workflow suggestions](PHASE-7.md#reviewable-workflow-suggestions-on-the-10-branch) in Tools → Skills. Shared history remains open.
- 2B partial, 65f8cda. [Reviewed Excel export](PHASE-2.md#local-excel-export-on-the-10-branch) in Tools → Parallel tasks. Synthetic workbooks passed. Live business research and official-source verification remain open.
- 1B partial, 543045a. Matching chooser and planner JPEG requests share one encoding within a single observation. No reuse across observations. Recheck supported formats and comparison measurements.
- 4B partial at fe77324. [UI delays and macOS CPU](PHASE-3-4.md#delayed-task-updates-and-macos-processor-samples) use active events. GPU/VRAM and physical thresholds remain open.
- 6D and 3A. 18aa2fd [paired stop](PHASE-6.md#paired-stop-during-delivery) passed the deferred receipt tests on desktop and simulated Android.
- 7B built: [the briefing by itself, places and notifications](PHASE-7.md#the-briefing-by-itself-and-what-the-phone-notices). A physical phone and battery tests remain open.
- 7B partial at cd7857f. [Local calendar](PHASE-7.md#local-calendar-and-morning-briefing) in Schedule, editable notes and one-read scope. Automatic delivery and other sources remain open.
- 6A discoverability, 5cf0808 [development guide](TRY-1.0.md) and Connections shortcut tested without opening a session.
- 7A partial, 86c02c2 [one-shot Android photo review](PHASE-7.md#ask-about-a-photo-on-android) and four Robolectric checks. Physical camera, model quality and owner voice remain open.
- 1A partial, d242cd4 [voice callback reconciliation](PHASE-1.md#early-launch-and-repeated-voice-callbacks) passed simulated race and duplicate checks. Distinct sentence IDs and real speech remain open.
- 2A partial, f89f0f9 [local cost and model time preview](PHASE-2.md#previewing-research-and-choosing-a-team-size) with automatic reader ceiling and slower-team fallback. Heuristic only. General semantic routing, role selection and real comparison trials remain open.
- 6D partial. Claude Code and OpenCode [discovery](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#claude-code-and-opencode-discovery) passed three times each on Linux. Client-initiated actions and real human approvals still need testing.
- 4B partial. [Independent memory check and Linux GPU pressure](PHASE-3-4.md#active-memory-and-linux-graphics-readings). Synthetic counters and resource limits checked. Physical device timings, Windows and Mac GPU coverage remain open.
- 5C partial. e9ef502 separate opt-in Android Preview build and identity, local signature only. Release installers and signed updates remain open.
- 1A partial. 6f14ef1 [Android speech reconciliation](PHASE-1.md). Simulated delayed app lookups and late dispatch covered. 1586570 added Settings search links for Swarm, Orchestrator and related controls. See [navigation](TRY-1.0.md).
- 7C partial. [Shared conversation](PHASE-7.md#shared-conversation) offers live, manually reviewed text between paired devices. Automatic history sync is off. Physical device and accessibility checks remain open.
- 7C, history: [built on both](PHASE-7.md#history-on-your-devices), off by default, with keep time, search, export, sharing between paired devices and deletion on both. Two real devices remain to be tried.
- 2A partial. [Choose an authorized faster model for each role](PHASE-2.md#choosing-models-from-saved-speed-tests). Desktop Settings and Tools control which alternatives are allowed. Tested with scripted workers. Real model quality, dependent research and semantic routing remain open.
- 1A partial. [Named window restore on X11 and macOS](PHASE-1.md#restore-an-existing-window-on-linux-x11-or-macos), with a real Mousepad trial on X11, simulated macOS calls and no change to the MCP minimize tool.
- 4B partial. [Delay the second task between actions under pressure](PHASE-3-4.md#two-active-tasks-under-pressure) and check macOS internal battery state. Real hardware, GPU support outside Linux and independent network latency remain open.
- 1A partial. [Accelerated prefix matching on desktop](PHASE-1.md#installed-app-matching-during-speech). Model-free simulated comparisons, performance and memory measured. A real Pentium microphone-to-action check is still needed.
- 6A and 3B discovery. [Open the requested Tools page at startup](TRY-1.0.md#launch-directly-into-tools-on-windows-macos-or-linux) after setup. No access or permission granted on entry.
- 1A partial. [Android per-turn app matching](PHASE-1.md#android-app-matching-during-speech) improved warm matcher latency on the JVM. Real phone and microphone timings remain open.
- 2A partial. [Shared product comparisons](PHASE-2.md#public-product-comparisons-across-languages) passed 34/34 prepared cases on each platform. This covers named products and specific questions. Open-ended classification remains open.
- 2B partial. [Incomplete Maps workbooks](PHASE-2.md#partial-maps-results-and-incomplete-workbooks) retain matching rows from a reported shortfall. Live results and official sources remain open.
- 6B partial. [The session key is tested](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#the-session-key-tested): missing, wrong, expired and revoked keys, disconnects, places and isolation, with four real clients on Linux. A gap in the approval of [keys by another name](PHASE-6.md#other-names-for-a-key) is closed. Packaged Windows and Mac, Cursor and OpenClaw remain open.
- 1A partial. [Everyday orders that are one key press](PHASE-1.md#everyday-orders-that-are-one-key-press) need no model, 30/30 in a real Chromium on Linux. The 50 ms goal is met there: median 4 ms, 33 ms through the command bar, before it 116 ms. Windows and Mac timings remain open.
- 1A partial. [Everyday orders by voice](PHASE-1.md#everyday-orders-by-voice-without-sending-the-sound): twelve harmless ones after "Jester" are understood on the computer, with nothing sent. 336/480 in synthetic voices of 40 new speakers, 5 wrong in 1,920 clips. No person has tried it, and the pause of 0.7 s that ends a sentence keeps speech end to action above the 500 ms goal.
- 1C partial. `jester measure` tells the parts of the start and where a slow one is stuck. It found [35 s of name lookup](PHASE-1.md#the-36-second-start-on-a-mac) on the Mac runner.
- 2A, 3A and 3B partial. [One request, several tasks](PHASE-2.md#one-request-several-tasks): dependencies, shared results, one writer per file, one owner of the screen. Tested with played models and real files. Plans by a real model and real Windows programs side by side remain open.
- 2B partial. [Lists of businesses checked on their own websites](PHASE-2.md#lists-of-businesses-checked-on-their-own-websites), in Excel, with sources, duplicates joined and shortfalls said. Live for Pune: 88 of 100, 8 confirmed on their own website. The browser step that fills the gap was not tried with a real model.
- 1A partial. [Your words on the pill while you speak, and an app that opened too soon goes away again](PHASE-1.md#your-words-while-you-speak-and-opening-too-soon). Real recogniser with synthetic voices, undo on a real X11 screen. Windows closing is written and not tried; on a Mac an early app stays open.
- 1B partial. [A screen that hasn't changed is read once](PHASE-1.md#a-screen-that-hasnt-changed-is-read-once), and again as soon as anything speaks against it. Not measured yet. No part was moved to native code or Rust, since no measurement asks for it.
- 4B partial. [Graphics load on Windows, Mac and NVIDIA under Linux, and the network's own time](PHASE-3-4.md#graphics-cards-on-windows-and-mac-and-the-network-by-itself). The limits are guesses until a real card under load was tried.
- 7A partial. [Prefer my voice](PHASE-7.md#prefer-my-voice): taught with five sentences, kept as numbers on the computer, deletable, approves nothing. On recordings of 26 people it kept 66 of 66 sentences of the owner and left out 206 of 300 of others. A real microphone, a second day and the phone remain open.

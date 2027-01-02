# Build status and resume checkpoint

Read [the delivery register](ROADMAP-1.0.md), this file from the bottom and /workspace/JESTER_HANDOFF.md after any interruption. Continue on **feature/jester-1.0** from 59db32a. The earlier plan, initial checks and feature/jester-next notes below are historical. Preserve raw checks, failed runs and outstanding items. No release until separately authorized.

| Phase | State | Next dependency |
|---|---|---|
| 1. Responsiveness | Linux repeat complete | Physical Windows and Mac |
| 2. Orchestration | 91 shared cases and live comparison tested | Expanded live workloads and physical phone |
| 3. Desktop workers | Windows queues simulated | Physical focus, Maps and document scenario |
| 4. Capacity | Pressure policy tested | Hardware and provider measurements |
| 5. Setup | Verified file staging, Linux packages and Android development APK checked | Physical upgrades and signing |
| 6. Inbound MCP | Private stdio, launcher and idle checks | Physical consent and cross-platform launcher tests |
| 7. Personal features | Local reminders tested, other sources evaluated | Physical privacy and battery tests |
| 1.0 validation | In progress | Cross-platform evidence |

## 2026-12-28 UTC — Plan checkpoint

Baseline v0.9.0 at 56cb348ce5cc19ef8ce74c69154c795baae43a8c. Branch feature/phase-1-responsiveness. No application edits yet. Next inspect existing measurements, obtain repeated baseline data, address measured overhead, add regressions and record before/after data. Preserve the distinction between Linux evidence and unmeasured Windows laptop experience.

## 2026-12-28 UTC — 1A baseline

Before application edits, two fresh processes on Linux with Qt offscreen under Xvfb reached the pill event checkpoint at 1.19 s and 0.96 s. The [raw baseline](data/phase1-baseline.csv) labels the working checkout “candidate” at d06ee73, identical product code to v0.9.0. A separate one-round harness smoke test passed. With one warmup per condition, 20 simulated scrolls per condition had median dispatch of 20.91 ms with tools ready and 220.98 ms with a simulated 200 ms wait. One discovery per command. All had one action and zero model calls. See bench/responsiveness.py. Do not infer Windows timings.

Profile observations in core/jester_core/loop.py and tools/kit.py show discovery before local dispatch. It can wait for starting MCP services. Keep both observations because the second one checks the previous action. First-launch config validation, Qt imports and input initialization cost time. The real app also needs input listeners at startup. No decision to defer safety checks. Next test avoiding discovery for complete local commands, preserving planner fallback, and handling natural minimize requests.

## 2026-12-28 UTC — 1B implementation checkpoint

- Baseline harness commit 3b978d3. Application and tests a37c957. Local queues skip catalogue discovery. The planner picks tools once on fallback, ahead of observation. No change to the time limits, observation count, physical input or approvals. Minimize requests with a trailing “for me” can take the existing local path after transcription. No new wake phrases.
- Ten new regression cases failed before edits. A first combined run exposed a final “, please” parsed as an extra target. After the fix, 75 focused tests passed, including both the original and polite hands-free variants. The original three-window test remains in desktop/tests/test_window_commands.py. Ruff F821/F823 passed.
- Full suite and synthetic shortcut checks in progress at this checkpoint. Local scratch results under /workspace/scratch/p1. If interrupted, inspect suite.log and voice.log before repeating. Next run the alternating paired benchmark alone after tests finish. Use fresh filenames to preserve previous trials.
- Roll back just the application and corresponding tests with a revert of a37c957 if tool availability, safety or routing regresses. The measurement changes can stay independent.

## 2026-12-28 UTC — 1C Linux checkpoint

At f3d88ac the application still matches a37c957. Full Python suite on Linux, Qt offscreen with Xvfb, 3,488 passed and 52 skipped in 247.59 s. The skipped Openbox three-window X11 test then passed separately with Openbox 3.6.1. Original triple minimized in 87.5 ms and repeat returned already minimized in 21.7 ms, one sample each. Voice shortcuts recognized 11/12 eligible clips and triggered no wrong shortcuts in 160 cases. The faster US Chrome request missed. See [method and device checklist](PHASE-1.md) and [voice CSV](data/phase1-voice.csv).

## 2026-12-28 UTC — Historical Phase 1 checkpoint

**Phase 1 is active. The first increment is complete.** On feature/phase-1-responsiveness read [the results and test protocol](PHASE-1.md), [paired data](data/phase1-paired.csv) and [plan](BUILD-PLAN.md). All 360 paired rows saved. Controlled delayed dispatch median 220.76 → 15.93 ms. Ready dispatch median 18.42 → 16.25 ms, p95 22.08 → 27.54 ms. Startup benefit unproven. Four extra virtual worker cases passed. Both optional recording tests initially failed to find the model. Test-only repair 466130c, then 152 passed across both audio files. No outstanding test jobs.

**Next action for 1C** — Repeat ready-condition dispatch with more samples, check scheduling and CPU variability, then run the matched packaged Windows tests on Pentium and modern hardware following PHASE-1.md. Keep the faster US Chrome miss as a regression case. Compare startup and first use together before deferring work. Include speech timings, tool availability after failure and the three-window sequence. Follow up with Mac and Android coverage. Record results here and in the external handoff. Phase 2 routing evaluation follows Phase 1 review. No merge, release or web publication in this increment.

## Continuous build

New instruction supersedes the Phase 1 stopping point. Continue all phases in feature/jester-next. The separate feature/claude-platforms worktree starts at 9932bf5 with [its brief](CLAUDE-CODE.md). Claude Code is unavailable here. No platform changes assumed. Check its branch before integration. Pending hardware work does not prevent independent increments. Keep the exit checks open until verified.

### 1C repeat and Phase 2 baseline

16 paired rounds, 704 correct commands. Ready p95 31.17 → 26.59 ms. See PHASE-1.md. Hardware evidence outstanding. Before changing routing, scored 51 fixed development cases at 56cb348 with bench/routing.py. [Raw baseline](data/routes-before.csv). Next implement and verify Phase 2, keeping automatic launches gated.

### Phase 2 desktop increment

b4fe0d2, [routing evidence](PHASE-2.md). 96 focused tests passed. Labeled decisions improved from 35/51 to 51/51 at a higher local routing cost. Keep live comparisons and Android parity open. Next add Phase 4 admission protections before extending Phase 3 concurrency.

### Phase 4 admission before Phase 3

411 tests passed across settings, admission, tools, research and background execution. New economy setting blocks new pairs, low battery and sustained high sampled CPU impose a ten-second cooldown. No idle sampling. Static restrictions remain. Physical threshold and provider latency validation remain open. Next implement the opt-in Windows queues and scoped controls. Keep parallel_windows off by default.

### Phase 3 and live Phase 2 checks

6815173, 143 tests passed, five skipped in the first queue run. All six queue tests subsequently passed including scoped voice pause. [44 scheduler samples and capacity decisions](PHASE-3-4.md). [Nine live museum comparisons](PHASE-2.md) with both domains read, eight exact matches. Separate real Maps, Windows, macOS, mobile and battery verification remain open. Next Phase 5 setup, then inbound MCP and personal features.

### Phase 5 desktop setup

[Destination disclosure](PHASE-5.md) at 84d8514. 57 focused tests passed and 31 slot tests passed on recheck. No change to user model choices. Platform and installation checks pending. Next Phase 6 local inbound MCP with restricted operations, approval and cancellation.

### Phase 6 restricted MCP

40050c5. [Protocol, boundaries and results](PHASE-6.md). 38 tests, 10/10 subprocess trials. No network server. Additional client authentication, independent clients and real physical approval checks remain open. Next Phase 7 opt-in contextual reminders and evaluation of additional data sources.

### Phase 7 desktop and integration

902e6c7. [Opt-in reminders, data decisions and timings](PHASE-7.md). 385 passed and one skipped in the first focused run. Command bar history exclusion added after review, seven reminder tests passed. Next verify the full Python suite, an external MCP client, queued work after settings changes, and Maps result completeness. No release actions.

### Integration and packaging checkpoint

- 6565cf6 passed six independent SDK trials. 2627afe passed 103 focused checks after improving revocation and status.
- First expanded Linux suite during development reported 3,546 passed, 38 skipped and one failure in test_peer.py. A rejected remote phone connection could free its slot before the rejection was counted. 07db549 records the event under the lock first and checks the count per rejection in the test. All 19 peer tests then passed. Keep this correction independent of the optional features.
- [Maps read results](PHASE-2.md#maps-evidence-after-live-checks) showed no usable Maps pages. 824d9a7 checks evidence and requested counts and adds local pagination. 131 focused tests passed. To revert the result changes, revert 824d9a7 and disable automatic research. Turn off parallel windows to roll back native parallel work.
- Running full regression at 824d9a7 and local Linux package tests. See /workspace/scratch/next/suite2.log and checked-*.txt in pkg and baseline. Both initial frozen CLI tests failed on a missing file from the Cloud Python runtime. Preserve the runtime policy file in both disposable builds. No release or platform branch changes.

### Linux package and overlap checks

- [Linux overlap](PHASE-3-4.md#linux-overlap-test) ran two Maps reads while launching Firefox and then checked a disposable spreadsheet. Firefox was in front. Neither page supplied useful Maps results. The first write was correctly refused. The second attempt checked both cells after moving the destination outside configuration storage. A teardown problem was logged. See the raw attempts.
- [Distribution](PHASE-5.md#linux-distribution-checks) covers wheel replacement, rollback, removal and frozen self-tests. Both builds needed the Cloud runtime policy file and a local PortAudio dependency. No binary distribution. bb4e49c adds a cross-platform measurement runner, with seven offline harness tests. The platform workstream should reuse it and extend physical tasks instead of duplicating that runner.
- Second full suite at 824d9a7, with XTerm and real Chromium enabled, passed 3,553 and skipped 36. One test failed during the live Firefox trial. test_voice_page.py used a wall-clock polling loop that could stop before Qt dispatched a scheduled setup callback. 98eafed changes the test to use Qt's event loop and a later exit timer. No change to application startup. Full rerun after the paired Linux measurements.

### 2026-12-28 UTC — Resumed in Codex

Recovered the previous run. 3,561 Python tests passed, 36 skipped in 307.98 seconds. The earlier timed voice setup test passed after the test-only Qt change. The new packaged validator check ran separately. 317 settings and schema tests passed. Frozen builds of 0c5eec7 passed both self-tests with the same local runtime additions as above. Revert 0c5eec7 to restore normal compilation. Both six-pair measurements preserved in docs/data/package-linux.csv and docs/data/package-optimized.csv. Investigating startup variations with config-only comparisons. Android parity tests and desktop admission rechecks in progress.

### Android parity checkpoint

f782274. [Platform record](PLATFORM-STATUS.md). 57 shared routing cases passed in Kotlin and Python. JVM agent tests 1,811 passed, eight skipped. Desktop integration 411 passed. No Android SDK detected. Next check the queue shared by optional connection warmup and actual speech recognition in ListenService. Keep the physical device checks open.

### Frozen validator decision and Android queue baseline

[Paired Linux results](PHASE-1.md#frozen-linux-runs-during-integration) include the invalid initial CLI invocation and corrected measurements. First package median startup 1.120 → 1.225 s, second 0.790 → 1.000 s. Same-executable control favored precompilation in 6/12 wall-time pairs. f80b7b5 reverts the precompilation experiment. No startup improvement claim. Android isolated warmup baseline at 9c2e37c, loopback, 14 rows including warmups. Rerun underway after moving speculative preconnect off the transcription queue. No new background listeners.

### Shared pressure status

3b37388. 26 passed across the desktop app, Tools and admission. Rechecking availability in Tools no longer discards the scheduler's cooldown. [Details](PHASE-3-4.md#shared-pressure-status). Android JVM verification running separately.

### Android speech preparation and capacity

a729089. [JVM measurements and raw trials](PLATFORM-STATUS.md#android-voice-queue-and-pressure-checks). A controlled 350 ms probe delay gave queue-to-transcript p50 of 398.10 → 9.62 ms. No imposed delay 91.43 → 90.38 ms. No real phone claim. Full agent suite 1,814 passed, eight skipped. Staged checksum-verified Android 35 platform and 34.0.0 build tools from Google's repository for an app-level attempt. No release signing.

### 2026-12-28 UTC — Linux integration and further routing evaluation

At 6d247b6 the expanded Linux regression run passed 3,564 with 36 skipped in 330 s. Included virtual X11, Chromium, prerecorded speech checks and bench/test_packaged.py. See [exit checks](PHASE-CHECKS.md) for unsupported hardware. The first two Android Gradle app runs lacked a usable Java compiler. Retrying with a temporary matching JDK. Added a separate 34-case routing set before scoring. It includes new mixed commands and corrections, private sources and public requests.

### 2026-12-28 UTC — Paired Android and desktop routing checks

- The app compiled using JDK 21. The Android 15 simulation at the initial phone checkpoint ran 16/16 TogetherTest checks with the Python peer. Rerun the release-variant tests with the new routing and setup changes.
- An initial desktop run passed 140 tests but reported a teardown error. “Yes approve it” while a background approval was showing could start unrelated foreground work. b9e4e35 responds locally and leaves the approval card in charge. The first expanded retry had 12 failures, including missing X and minimal test HUDs. Guarded the optional HUD state and reran on Xvfb. 224 passed. Revert b9e4e35 to isolate this change.
- [Routing evidence](PHASE-2.md#additional-automatic-routing-checks) at 4c7fca6. New labels went from 14/34 to 34/34 after tuning. Matched median 26.44 → 21.79 µs, p95 59.56 → 64.16 µs. Revert 4c7fca6 to restore the previous rules on both platforms. Next verify the full Android build and the latest desktop regression suite.

### 2026-12-29 UTC — Recovered full test results

After resuming, checked the saved logs and per-suite XML. Expanded Linux suite through 08827ba passed 3,568 and skipped 36 in 482.37 s. [MCP launcher](PHASE-6.md#direct-launcher-checks) passed six more SDK sessions. [Android provider and spending disclosure](PLATFORM-STATUS.md#android-provider-disclosure-and-full-simulation) at 014dd80 passed the 54 release-variant app tests with a simulated phone. JVM 1,857 passed and one optional recording test skipped. Rerunning with the three fixture variables set while building a development APK. Inspect phone5.log. Investigating the repeated Chrome miss while preserving stop priority.

### 2026-12-29 UTC — Recorded speech and idle resource use

Android agent rerun with Vosk and three supplied WAVs completed all 1,858 cases without skips or failures. [Idle stdio check](PHASE-6.md#idle-sessions) at 0e1ea21 measured about 19 MiB for metadata and 60 MiB for a separate dialog-capable child, eight successful checks. The Chrome clip was recognized exactly by the first decoder, then rejected by the second. Comparing stop behavior before adopting any change.

### 2026-12-29 UTC — Development APK, Mac measurement and local model setup

- [APK checks and rerun](PLATFORM-STATUS.md#android-development-apk-and-the-recording-rerun). Development key only. No physical device or distribution.
- ca074bb adds process birth time for the Mac measurement command. Verified the structure against Apple's headers. 16 benchmark, CLI and simulated API checks passed. Older packages missing ready_s still report missing fields. Verify on physical Macs.
- [Optional verified model staging](PHASE-5.md#optional-gguf-files) at bb411d6. 40 tests passed. All 21 local synthetic file checks at c8457d9 matched. Desktop integration started before this CLI addition, so keep the separate test counts.

### 2026-12-29 UTC — Voice and browser reliability

- [Speech checks](PHASE-1.md#diagnosing-a-fast-minimize-request) include a repeat of all 256 paired observations at fb89619. Both variants caught 48/48 explicit stops. The new vocabulary accepted 16/16 synthetic Chrome commands. The previous one accepted 15/16.
- The sixth Linux regression run had one Chromium failure, 3,579 passes and 36 skips. Targeted reruns reproduced the missing release even after 483539f removed a second pointer movement. The seventh integration run, started before the release synchronization change, passed 3,600 with 36 skips. A single passing suite did not settle the intermittent failure.
- ce8533a synchronizes the Linux pointer return with a trusted release event. Four new cases failed before the change, then all 22 page tests passed. Next measure the local browser connection and repeat the regression suite.

### 2026-12-29 UTC — Browser timing and public-site checks

[Native click](PHASE-3-4.md#native-browser-clicks-on-linux) landed once in 8/8 traced trials after synchronization. The first transport experiment did not change the socket setting. Kept it as a control. With socket options verified at fa8616b, all ten Chromium runs passed. Click plus release median 101.03 → 28.14 ms. ec6378a sets TCP_NODELAY on the local browser server only. [Public-site reads](PHASE-3-4.md#background-reads-on-public-sites) passed all 72 two-page observations including warmups across both orders. Parallel medians fell from 117.27 to 58.84 ms and 109.55 to 57.13 ms. One sequential p95 rose. Full Linux rerun in progress.

### 2026-12-29 UTC — Integrated branch checkpoint

At ec6378a the [expanded Linux run](PHASE-CHECKS.md#integration-results-on-2026-12-29-utc) passed 3,606 with 36 skips and no failures in 313.62 seconds. Rechecked Android XML reports, the local development APK digest, its v2 signature, archive integrity and 4-byte alignment. No change in Android or spec since 014dd80. Removed the temporary Robolectric dependency symlink from the build environment.

The [integrated comparison](PHASE-1.md#integrated-branch-repeat) at ef864ff retained all 360 observations. All 264 simulated commands executed once without a model request. Dispatch with the synthetic 200 ms wait fell from 219.95 to 16.33 ms. With tools ready the medians were 16.64 and 16.31 ms. Startup to the Qt pill event was 975 and 980 ms. No Windows timing claim.

Every phase has an implementation or evaluation record. The next priority is the physical Windows portable comparison, including microphone timing, exactly-once application control and real UI Automation under interruptions. Also repeat Maps with usable listings and an independently approved workbook, test macOS and physical Android, and validate signing, upgrades, resource thresholds and privacy on devices. See [remaining checks](PHASE-CHECKS.md). All work remains local on feature/jester-next. No distribution, merge, tag or website changes.

## New 1.0 scope after v0.10.0

The user restated all seven phases after reviewing the shipped UI. The new [delivery register](ROADMAP-1.0.md) supersedes the earlier plan's narrower exit criteria. Codex goal active on feature/jester-1.0. No phase is complete yet. Check the register and handoff on each resumption.

### 1.0 development branch after the v0.10.0 UI review

- 6A–D partial through 05300cf. See [external agents](PHASE-6.md) for how to use the new page and raw trials.
- 3B partial at 3bd0a13. See [Active tasks](PHASE-3-4.md) and the six paired trials. Manager controls passed four focused tests including approval separation and stale task identity. A broader run found an order-dependent failure in the Qt cleanup test. Changed the HUD fixture to initialize through Jester. Subsequent runs each passed 209/210 with different failures, first the X11 window list (passed alone) and then a transparency check with two black pixel runs. Repeating under Xvfb with reset disabled. 4A next.
- 4A/4B partial. c9456c9 and 90bcfe9 add [desktop profiles and adaptive research](PHASE-3-4.md). 93 checks for admissions, active tasks, coordination and budgets passed. Broader 582/583 run had the X11 window issue again. After environment restore a probe saw both XTerm windows via xdotool while Jester returned zero. A rerun with tracing passed 180/180. Repeat before concluding reliability.
- 741fdda waits for live X11 selection ownership and reciprocal window-manager properties in the test. The old check could accept stale properties. Four traced 180-case passes and a later uninstrumented 606-case pass including the stricter test. The original intermittent failure's cause remains unconfirmed. 4841feb adds [Performance](PHASE-1.md), 81 focused tests passed. Branch remains local. Next paired Android requests with their own phone approval.
- 69476a8 adds [paired Android consent](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#paired-android-tasks), a separate opt-in in Tools → External agents. 130 desktop and 59 debug Android app checks passed. See Phase 6 for fixture retries. Next 1A browser search and 6C native app workflow.
- f8b555c. Desktop and Android [browser search](PHASE-1.md#named-browser-search-on-the-10-branch). Python 262 passed, Android JVM 1,874 passed with Vosk. 192/192 local search results matched. No installed microphone tests.
- 1A and 6C partial. 5b7859b selects named desktop tabs locally, 18 unit checks passed. [Native Mousepad workflow](PHASE-6.md#native-app-workflow) passed nine times. Paired runs used nine scripted model calls before and zero after, with no overall time gain. Next 5A.
- 5e6e7c2 adds the [first-run guide](PHASE-5.md#first-run-desktop-guide). 56 checks passed. Next 5B opt-in local Ollama installer with digest checks and a local inference probe.
- 5B partial, 83aa5f3 and a8492ee. [Local guide, caveats and raw measurements](PHASE-5.md#guided-local-ollama-setup-on-the-10-branch). Two Linux frozen selftests passed with local dependencies at 7faa56a including the new 6A relay check. 7faa56a and 8fb5022 add [task cursor markers and Windows takeover](PHASE-3-4.md#virtual-cursors-and-takeover). 135 focused passed. Full desktop and core run started. Next 7C opt-in repeated workflow suggestions.
- d100226 [workflow review](PHASE-7.md#reviewable-workflow-suggestions-on-the-10-branch), 129 focused tests passed. Initial full core/desktop run started on 8fb5022 reported 3,679 passed, 45 skipped and three failures. f790311 corrects Settings navigation expectations and the cursor palette. 18aa2fd fixes the unacknowledged paired-task stop race on desktop and Android. Forced missing acknowledgement reproduced the failure before this change. 117 related Python tests passed afterwards.
- 65f8cda [local Excel export](PHASE-2.md#local-excel-export-on-the-10-branch), 71 focused tests passed. A second full Linux run started on this revision. 543045a shares an encoding between the chooser and planner. The old test counted 3 encodings for 2 observations, the new test counted 2. All 20 chooser checks passed. Further checks pending.
- The second Linux integration run started on 65f8cda passed 3,689 with 45 skipped in 485.14 s. Later changes have separate results. After workspace recovery, both [frame encoding trials](PHASE-1.md#one-encoding-within-a-single-observation) are recorded and 147/147 targeted checks passed at normal priority. fe77324 uses existing UI events and adds macOS CPU readings, 40 checks passed. Android app tests at 18aa2fd passed 60/60, including delayed receipts.
- cd7857f adds the [local morning briefing](PHASE-7.md#local-calendar-and-morning-briefing) in Schedule. 28 focused tests passed. The CLI and GUI Linux development builds passed selftest with the same host prerequisites as the earlier relay test.
- 5cf0808 links the [development controls](TRY-1.0.md) from the README and explicitly labels the inbound MCP path from Connections. One test needed an X server. The rerun on Xvfb passed 53/53 including navigation without a session.
- 86c02c2 [Android camera review](PHASE-7.md#ask-about-a-photo-on-android) passed 4 Robolectric checks. Full app suite started. d242cd4 fixes [three reproducible voice delivery failures](PHASE-1.md#early-launch-and-repeated-voice-callbacks). 118/118 tests and 24/24 correct replays with no extra actions, slower first delivery during Android testing.
- Android app [64/64](data/android-photo-suite.csv), 14 Robolectric classes in 7m13s. The [voice replay repeat](data/voice-replay-quiet.csv) avoided all 120 additional actions with a 1.62 ms first-delivery median increase.
- f89f0f9 research estimates and worker ceiling. 109 passed and 4 missed routes when three readers were always budgeted. After adjusting to fit two, 114 passed. [Raw measurements](data/research-estimate.csv). Full core and desktop run started on this revision.
- [CLI discovery](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#claude-code-and-opencode-discovery) passed 3/3 with each of two more clients, zero provider calls. The discovery test uses temporary homes. No credentials required.
- The core and desktop Linux run started on f89f0f9 finished with 3,705 passed, 45 skipped in 494.68 seconds. Android debug packaging succeeded in 7m42s with a local debug signature verified by apksigner. No physical device tested. d2cb405 records the client checks. Subsequent hardware sampling had [180/180 focused passes](PHASE-3-4.md#active-memory-and-linux-graphics-readings).
- e9ef502 isolated Android Preview build (9m28s) and 6f14ef1 early speech plus app identity fixes. 1586570 Settings search, 69 focused desktop checks. Preview APK assembly with nine camera and speech checks passed in 5m58s before Shared conversation was added.
- 70011b6 Shared conversation passed 219 focused desktop checks and an Android-to-Python exchange. Full Android preview app suite passed [70/70 in 15 classes](data/android-preview-suite.csv) with Robolectric and the Python peer. Gradle completed testPreviewUnitTest and assemblePreview in 14m21s under load. Verified dev.jester.app.preview version 1.0.0-dev-70011b6-preview, min SDK 30, target SDK 35, local v2 development signature, non-debuggable, ZIP integrity. APK SHA-256 `ab01aedd60858b5635475f5b822d77a39525d4bc800c53dc00895fd3a6e376e4`. No physical phone tested.
- Role selection and unified admission. First combined run had 494 passes and four failures from missing schema entries. After adding both fields to the schema and adding two tests the [role and settings checks](PHASE-2.md#choosing-models-from-saved-speed-tests) passed 500/500 in 125.66 seconds. No paid calls.
- dbdf3a5 model choices. bacf041 local window restore. [52 window checks and 44 real X11 state checks](PHASE-1.md#restore-an-existing-window-on-linux-x11-or-macos). Paired task pressure and macOS battery update passed 162 tests in 10.17 seconds including simulated discharging, invalid counters, stop, pause, first worker blocked on approval and time exhaustion. [Synthetic pressure data](data/pair-pressure.csv).
- Linux full core and desktop suite started at bacf041 passed 3,743 with 45 skips in 308.16 seconds. 9fa502c PyInstaller development self-tests passed for the Linux app and CLI after restoring the local wake-model build input. Desktop speech matching then passed 293 focused tests and 10,000 generated equivalence checks. [App matching performance](PHASE-1.md#installed-app-matching-during-speech).
- [Direct Tools startup](TRY-1.0.md#launch-directly-into-tools-on-windows-macos-or-linux) passed all 27 CLI and desktop app tests, including external access off, setup first and a fallback command bar with neither tray nor global hotkeys. Tested on Linux with Qt offscreen.
- c0449b9 [Android app lookup](PHASE-1.md#android-app-matching-during-speech) passed 1,875 agent tests including the native Vosk fixture. feb4630 [local public comparisons](PHASE-2.md#public-product-comparisons-across-languages) passed 245 focused Python tests in 10.59 s and 1,909 Kotlin agent tests. Added 34 shared cases including 19 exclusions.

## 2026-12-31 UTC — After v0.11.0

Branch `claude/trusting-rubin-a5kfqg` from ea8cea0 (v0.11.0). `main` is at 7802bf5, which is [v0.11.1](https://github.com/Projectmonetspace/Jester/releases/tag/v0.11.1). The commits after 7802bf5 are on the branch only and not part of 0.11.1.

**v0.11.1 is out**, published by hand on 2026-12-31 because this session's access to GitHub refuses tags (HTTP 403). All its builds passed and self-tested: Windows installer and zip, Linux tar.gz and deb, Mac dmg and zip, Android APK, two wheels. All nine match the three checksum files by GitHub's own digests, and each has an attestation (its signature was not checked). It brings back the Mac download, missing since v0.8.0, and the Android one. Nobody has reported installing them yet: no run on a real Mac, Windows PC or phone is known here.

**v0.11.0 has no Android APK and no Mac download.** Its Android and Mac builds failed, so their files were never attached. Windows, Linux and the wheels are there. The Mac download has been missing since v0.8.0, the last one that had it. A published tag is not moved, so this needs a follow-up version. The six files that are there match SHA256SUMS-desktop.txt by GitHub's own digests, and each has an attestation (its signature was not checked).

| Failure in the v0.11.0 builds | Cause | Fixed in |
|---|---|---|
| Android `LoopTest` | The test spoke before the loop was waiting | 9b3d7f4 |
| Android `TogetherTest` with the desktop peer | Qt's system libraries missing on the runner | 9b3d7f4 |
| Mac `test_require_local_launcher` | python.org's Python hands over to Python.app | 9b3d7f4, bd389c4 for Windows |
| Mac start over 12 s | [A name lookup before the pill](PHASE-1.md#the-36-second-start-on-a-mac) | 209d273 finds it, bd389c4 |

- 2ccbb79, 72b5a3d [session key tested and hardened](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#the-session-key-tested). 2ccbb79 by itself crashed the suite on all three systems; 72b5a3d is the fix.
- 5d7a0e7 [safety: other names for a key](PHASE-6.md#other-names-for-a-key).
- c0a5562 [everyday orders without a model](PHASE-1.md#everyday-orders-that-are-one-key-press).

Local Linux checks on the tree of c0a5562: core 2,929 passed, 3 skipped, and Kotlin agent 1,958, 0 failed, 8 skipped, both before the lookup fix, whose own 27 tests then passed. Desktop in parts, no failures. One of those parts hung once in `test_extension.py` on an X11 reply that never came, while other parts ran beside it. The file then passed 3/3 and the part passed again. Cause unknown; look here first if it comes back. Android app tests ran only in CI. No paid model calls.

CI at c0a5562: Android, Windows, Linux with Python 3.11 and the Mac app build passed. Two jobs had one failure each, both fixed after it: the Mac tests (the new key test asked for Insert, which a Mac doesn't have; the driver now says so clearly too) and Linux with 3.13 (`test_beside.py` allowed 100 ms where a busy runner took 117; its simulated models are now slower, so the same proof has room).

The Android app built at 040ef43 or before has the signing certificate of the v0.10.0 APK (compared by hash), and 0.11.1 has a higher version code, so it should update in place. Not tried on a phone.

Release candidate a67c644, version 0.11.1: the Windows, Linux, Mac and Android downloads built in CI and passed their self-tests. Locally the core has 2,930 passed, 3 skipped, and the two Python packages install into an empty environment and report 0.11.1.

One local part hung in `test_measure.py`. A settings window that another test had left open with a change asked whether to save it when the app quit. It happened every time in that order of files, never in CI's order; the tests now clear such changes, and that order and the whole part pass. The older hang in `test_extension.py` is another one: the virtual screen never answered a mouse move. 21 more runs under load passed, so it stays unexplained.

The Mac tests then failed once at 9e7ecc8, in `test_admission.py`, and it was a race in the app: the second swarm task could start before the first had registered, and so take a step although memory was short. v0.11.0 has it too. A test that holds the first task back failed before the fix and passes now. Desktop suite after it: 941 passed, 38 skipped, all three parts at once.

7802bf5 passed everything on the branch. On `main` the same commit had two red runs, neither from the app: GitHub had no Mac for 15 minutes and dropped the jobs, and `test_agent_link.py` looked for the malformed key `abc` in a path whose random folder name contained it (5e3f596 takes a longer one). Both were started again.

The hang in `test_extension.py` came back once and was looked at while it hung. The X server (Xvfb 21.1.12) had read the mouse move and the question after it, 40 bytes, and never answered; it did answer a new program, and it was listening on that connection. Two more requests sent on it were read and not answered either. Letting another program take and release the server changed nothing. So Jester and python-xlib waited rightly, and the fault is in the server or on its side of the connection. Not fixed: Jester would wait for ever if a real X server did this. Seen twice in some 30 runs of that part, always with other parts beside it.

The second Windows run on `main` hung for 25 minutes in `test_measure.py`, until it was stopped. Its log showed the event loop of `jester measure`. Two timers, of 3 and 3.1 s, could come in the wrong order, and then nothing ended the loop: Qt did that in 48 of 400 pairs here, and forced into that order the old code never came back. b02792f fixes it. The run passed when it was started again. v0.11.1 has the fault, but only with a very short `--idle`; the default of 15 s is safe. The Python workflow now stops after 30 minutes.

be61f53 [browser orders without reading the screen](PHASE-1.md#everyday-orders-that-are-one-key-press). Local Linux checks on it: core 2,947 passed, 3 skipped; desktop 947 passed, 38 skipped; Kotlin agent 1,958, 0 failed.

[Everyday orders by voice, without sending the sound](PHASE-1.md#everyday-orders-by-voice-without-sending-the-sound): twelve harmless orders after "Jester" are understood on the computer. 336/480 with the voices of 40 people not heard before, 5 wrong in 1,920 clips, all synthetic. End of speech to the command 832 ms, of which 700 ms is the pause that ends a sentence, so the 500 ms goal is open. To take it out again, pass no `orders` in `app.py`. Local Linux checks with it: core 2,964 passed, 3 skipped; desktop 953 passed, 39 skipped; the two voice test files with the real recogniser 179 passed, none skipped; Kotlin agent 1,958, 0 failed, 8 skipped.

On 2026-12-31 the order of work changed: first build the missing parts of every phase and make them work, then tune. So the measuring of 1A stops here for now.

[One request, several tasks](PHASE-2.md#one-request-several-tasks) (2A, 3A). Local Linux checks with it: core 3,007 passed, 3 skipped; desktop 976 passed, 39 skipped. The Windows run of f2407b0 failed one live check: with Edge already open, the page of a search had no title after 10 s. The next run shows whether it comes back.

[Lists of businesses checked on their own websites](PHASE-2.md#lists-of-businesses-checked-on-their-own-websites) (2B) and [your words while you speak, with early opening taken back](PHASE-1.md#your-words-while-you-speak-and-opening-too-soon) (1A). Local Linux checks with both, before the words got a setting of their own: core 3,044 passed, 3 skipped; desktop 991 passed, 39 skipped. With the setting, the 1,479 tests of voice, listening and settings passed.

[A screen that hasn't changed is read once](PHASE-1.md#a-screen-that-hasnt-changed-is-read-once) (1B) and [graphics cards on Windows and Mac, and the network by itself](PHASE-3-4.md#graphics-cards-on-windows-and-mac-and-the-network-by-itself) (4B). The first full run with 1B had 11 failures in `test_page.py`, all from one missing default in the device; fixed. The run after that: core 3,047 passed, 3 skipped; desktop 1,035 passed, 39 skipped; none failed.

[Signing in, and asking before another company gets the work](PHASE-5.md#signing-in-and-asking-before-another-company-gets-the-work) (5A, 5B). Local Linux checks with it: core 3,108 passed, 3 skipped; desktop 1,040 passed, 39 skipped; the Kotlin agent's tests passed. One desktop part hung again in `test_extension.py`, the fault of the virtual screen described above, and passed when run in two halves. The Android app itself is only built in CI.

[Updates that are checked, installed and taken back](PHASE-5.md#updates-that-are-checked-installed-and-taken-back) (5C) and [Cursor and OpenClaw](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#cursor-and-openclaw) (6D). Local Linux checks with both: core 3,110 passed, 3 skipped; desktop 1,096 passed, 39 skipped. `test_extension.py` hung again beside the others and passed alone; it now runs by itself here. The Android app builds locally too since today; most of its own tests fail here for want of files they download, so CI decides on those.

[Prefer my voice](PHASE-7.md#prefer-my-voice) (7A). Local Linux checks with it: core 3,122 passed, 4 skipped; desktop 1,108 passed, 39 skipped.

[The briefing by itself, places and notifications](PHASE-7.md#the-briefing-by-itself-and-what-the-phone-notices) (7B). Local Linux checks with it: core 3,140 passed, 4 skipped; desktop 1,118 passed, 39 skipped, 1 failed beside the others and passed three times alone (`test_launcher.py`, which waits for a window). The Android app's own tests now run here too.

[History on your devices](PHASE-7.md#history-on-your-devices) (7C). Local Linux checks with it: core 3,160 passed, 4 skipped; desktop 1,126 passed, 39 skipped; the Kotlin agent's tests and all 77 of the Android app's own passed, 24 of them against the Python side of the link. Earlier local Android runs, 7B's too, had skipped those 24 for want of that side; CI runs them. The first Android build failed on a name used twice; fixed. CI for the commit before failed in one timing-dependent test of the voice page on Linux; fixed here.

[A model on the phone itself](PHASE-7.md#a-model-on-the-phone-itself) (7D). Local Linux checks with it: core 3,160 passed, 4 skipped; desktop 1,126 passed, 39 skipped; the Kotlin agent's tests passed, with the real Gemma 4 E2B among them; all 78 tests of the Android app passed; the release build is 4.5 MB without engine or models. The Android build of the commit before failed in CI on a test that looked for the end of a service too early; fixed here.

**Next** — every phase has a working first version. [Where each item stands](ROADMAP-1.0.md#where-it-stands-2026-12-31). Tuning comes next, and the checks that need real devices and accounts.

7bd45d9 passed everything in CI: Windows, Linux and Mac tests, all downloads, and both Android emulator jobs. There both phone models were downloaded, answered without internet and were deleted. Its test sorted "Turn on dark theme" wrongly, with a shorter instruction than the app has. With the app's own, Gemma sorts 17 of 18 requests right and Qwen 16 (Linux); the emulator now uses that one and checks the answer.

Two tests that failed now and then had real causes. `test_launcher.py`: the virtual screen starts again when its last program leaves, and Jester raised an error if it asked for the window with the keyboard in that moment; now it says it can't tell. `TogetherTest`: the stand-in computer printed from several threads without a lock, so two messages could share a line and both were lost; only the test was wrong. Local Linux checks for 0.12.0: core 3,160 passed, 4 skipped; desktop 1,127 passed, 39 skipped.

**0.12.0 is published** (2026-12-31, tag at ebe790b), with files for Windows, Linux and Android. The Mac files were missing at first: GitHub had no Mac free for 15 minutes and cancelled that build. It was started again; it adds the files and the lines about them to the release by itself.

Checked on the published files, on Linux: all seven match their SHA-256 lists, and GitHub's proof names commit ebe790b or our workflow at the tag v0.12.0. The Android app has the certificate of 0.11.1 and says 0.12.0. All 20 links in the notes open. Both Python packages install into an empty environment. The programs from the `.deb` and the `.tar.gz` pass their self-test. Jester's updater, told that it is 0.11.1, found 0.12.0, proved, downloaded, unpacked and tried it in 8.9 s; it refuses the same files as 0.12.1. The published Linux app also came through a swap, the way back and a broken version ([try_update.py](../packaging/try_update.py)). Not checked: the Windows files on Windows beyond what the build itself does, an update on a phone, and a click-through from one published version to the next.

The Mac files of 0.12.0 were added to the release later that day by the build that was started again. Checked on Linux: the disk image and the archive carry GitHub's proof for the tag v0.12.0 and are refused as any other version. Nobody has opened them on a Mac here.

## Tuning, first round

Asked for on 2026-12-31: test all phases one by one and fix what is wrong. Commits dca0ba1 (phases 1 to 3) and the one after it. Everything on Linux, with a real model where it says so.

| Phase | Found | Now | More |
|---|---|---|---|
| 1 | Voice orders waited for the full pause; the first speech model lost short commands | 807 → 420 ms; the newer model first | [1](PHASE-1.md#everyday-orders-by-voice-without-sending-the-sound) |
| 2 | Nearly every plan was refused; a short trouble of the map service lost the list | 1 → 17 to 19 of 20 requests split; asked again | [2](PHASE-2.md#one-request-several-tasks) |
| 3 | Lists and dates on old-style pages could not be clicked | Fixed; the task takes 5 to 7 s | [3](PHASE-3-4.md#tuning-after-0120) |
| 4 | Nothing wrong | Limits hold under real load | [4](PHASE-3-4.md#tuning-after-0120) |
| 5 | Ollama cut long questions silently; two offered models could never work | Never cut; models that work | [5](PHASE-5.md#local-models-tuned-after-0120) |
| 6 | Agents had to guess when a task was over | The question waits for the end. Also: a save that shows nothing was repeated, once without asking; now always asked | [6](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#a-task-from-an-agents-own-model) |
| 7 | One sentence in three from others passed the voice check | One in seven | [7](PHASE-7.md#prefer-my-voice) |

Splitting a request is not faster on small look-ups, which was the hope; it costs about half.

Local Linux checks: Python 4,312 passed, 43 skipped, none failed; the Kotlin agent's tests passed, with the real Gemma 4 E2B among them; all 78 tests of the Android app passed, the 24 for the link between the devices three times more. The first Android run had 10 failures. Jester gave up on a server that answers Ollama's address in another way; it now asks it the usual way, and the tests' own server says at that address that it isn't there.

Not tested, still: a real phone, Windows PC, Mac or Pentium; a real microphone and person; real sign-ins; local models of 8B and 30B; an update clicked through between two versions; battery and graphics cards. No signing identities were bought.

a5b25fa passed everything in CI: Python, Mac and Android.

**0.12.1 is published** (2027-01-01, tag at 56027a6), with files for Windows, Linux, Mac and Android.

Local Linux checks for 0.12.1: Python 4,312 passed, 43 skipped, none failed; both packages install into an empty environment and say 0.12.1. The Android code is the one checked above.

Checked on the published files, on Linux: all nine match their SHA-256 lists, and GitHub's proof names commit 56027a6 and our workflows at the tag v0.12.1. The Android app has the certificate of 0.12.0 and says 0.12.1. All 18 links in the notes open. Both Python packages install into an empty environment. The programs from the `.deb` and the `.tar.gz` pass their self-test on a virtual screen.

**The first update from one published version to the next**, clicked through on Linux on a virtual screen: 0.12.0 found 0.12.1, had it ready after 7 s (fast connection) and was running as 0.12.1 5 s after "Restart". "Go back" took 5 s and left exactly the files of 0.12.0. The settings file didn't change. Found: if no key is saved, the setup window opens by itself right after the update, and its About page doesn't show "Go back" until you press "Check for updates" or open the window again. Fixed after 0.12.1, with a test that failed before.

Not checked: an update on Windows, a Mac or a phone, and the Windows and Mac files beyond what their builds do and a look inside.

## 2027-01-01 UTC — "Close the tab" closed them all

Reported by the user from the first use on a real Windows PC, with Chrome: new tab and search worked, "close the tab" closed every tab, one per turn. Cause: the AI model closed the right one, Chrome selected the next, and the model took that for the tab to close. Nothing in Jester counted. Fixed in both cores: [spec/closing.json](../spec/closing.json), `core/jester_core/closing.py`, `Closing.kt`, with shared cases in `spec/fixtures/closing.json`.

Tried in a real Chromium with four tabs on a virtual Linux screen ([all runs](data/close-tab.csv)). A scripted model that presses Ctrl+W three times closed three tabs in the version before, whatever was asked; now one, two or all three, as asked. With the default model, 8 runs, $0.001 in all: seven closed what was asked. For "close the tab which is open now" it tried to close a second tab both times, and was refused. In the eighth the click did nothing, and Jester asked before trying again; the script said no, so no tab was closed.

These runs found a second fault that could start the chain: a model that finished with `tab "Mail page" (selected)` as its evidence was told that this isn't on the screen. Jester now reads such a copied line.

Limits: a close button that is neither named, on a tab, nor described as closing by the model isn't recognised. Not tried on Windows or a Mac since the change.

**External agents** lists the steps per program, with a start command for Claude Code and OpenCode ([what was tried](https://github.com/Projectmonetspace/Jester/blob/v0.13.0/docs/PHASE-6.md#claude-code-and-opencode-discovery)).

Python: 4,420 passed, 43 skipped, none failed.

Android: 2,111 tests of the shared code and 78 of the app passed, one skipped, none failed. 662cd71 passed everything in CI: Python, Mac and Android.

**0.12.2 is published** (2027-01-01, tag at 07d7b71), with files for Windows, Linux, Mac and Android.

Local Linux checks for 0.12.2: Python 4,420 passed, 43 skipped, none failed; both packages install into an empty environment and say 0.12.2.

Checked on the published files, on Linux: all nine match their SHA-256 lists, and GitHub's proof names commit 07d7b71 and the tag v0.12.2. The Android app has the certificate of 0.12.0 and says 0.12.2. All 18 links in the notes open. Both Python packages install into an empty environment. The programs from the `.deb` and the `.tar.gz` pass their self-test on a virtual screen.

The published Linux program, with four tabs in a real Chromium: "close the tab" closed the one in front without a model, and "close the tab which is open now" closed one with the default model ($0.0001).

**From 0.12.1 to 0.12.2 inside Jester**, clicked through on Linux on a virtual screen: ready after 7 s, running as 0.12.2 after 3 s more. Setup opened by itself because no key was saved, and its About page offered "Go back" right away. Going back took 4 s and left exactly the files of 0.12.1. The settings file didn't change.

Not checked: an update on Windows, a Mac or a phone, and the Windows and Mac files beyond what their builds do and a look inside.

## 2027-01-01 UTC — 0.13, first round

Asked for: no model for simple work, direct tools for external agents with three ways of asking, several requests at once, every finding of the audit of 0.12.1, and splitting only where it pays. [What was done, measured, what failed and what is open](V0.13.md). The version number is still 0.12.2.

Local checks on Linux: Python 4,665 passed, 43 skipped, none failed. Android's shared code 2,167 passed, and the app's tests for settings and history.

At ca8c782 every check on GitHub's machines passed: Python on Windows 4,586 and 33 more on its real desktop, Linux 4,650 (Python 3.11 and 3.13), Mac 4,601; Android's tests, wake word and emulator. The programs for Windows, Linux and Mac were built as test files, passed their self-test, and each went through an update, an interrupted one and the way back (`packaging/try_update.py`). Nothing was attached to a release.

## 2027-01-01 UTC — 0.13, second round: approvals and Calculator on Windows

The user tried the test build with Codex on Windows: 50 s, 26 s of it Jester's work, 5 model calls, far too many questions. The 1.5 s claimed before had been measured on Linux only. Now there are three buttons for how often Jester asks, one place that decides for every way in, no model unless the agent asks for one, and the Calculator of Windows is waited for and read at its display. [All measurements, failures and what is open](V0.13.md).

- **Real Windows 11 and Server 2025 on GitHub's machines, real Codex program with a played model:** a sum took 0.6 to 0.7 s with Calculator open and 1.3 to 1.4 s from closed (Server 2.2 to 2.7 s), no model call, at most one question. Runs 53152492370, 53153087619, 53153813849 and 53154555744.
- **Linux:** the same, and Codex and Claude Code with a real model.
- **Local checks:** Python 4,763 passed, 43 skipped, none failed.
- **GitHub's machines** at 898f5df: Python on Windows and Linux passed, Mac 4,699 passed, none failed, and its app was built. Android passed at bc36ed2, the last commit with a change for it.
- **The user's own Windows PC, with Codex and its own model:** the single-step tool failed once after 28.19 s, because Calculator didn't come to the front. In words it then worked: 7.05 s of work, no model call, $0. Two tasks at once, cancelling and a question worked. The user asked for the release and for no more work on this.
- **Not checked:** a Pentium, and why Calculator stayed behind on that PC.

**0.13.0 is published** (2027-01-01, tag at a75700e), with files for Windows, Linux, Mac and Android. All tests and builds for the tag passed on GitHub's machines.

Checked on the published files, on Linux: all nine match their SHA-256 lists, and GitHub's proof names commit a75700e and the tag v0.13.0. The Android app has the certificate of the earlier releases and says 0.13.0. All 18 links in the notes open. Both Python packages install into an empty environment. The programs from the `.deb` and the `.tar.gz` pass their self-test on a virtual screen.

**From 0.12.2 to 0.13.0 inside Jester**, clicked through on Linux on a virtual screen: 0.13.0 was found, ready after 8 s, running after 4 s more. Going back took 4 s and left exactly the files of 0.12.2. The settings file didn't change.

Not checked: an update on Windows, a Mac or a phone, and the Windows and Mac files beyond what their builds do and a look inside.

## 2027-01-01 UTC — 0.14: computer use for any agent

Asked for: connect a program with a click and for good, one click to renew, proof by the real program, three ways of working (Jester Agent, Direct Control, Hybrid), the screen for any agent, one provider for everything, and measurements on real systems. [What is built, measured, what failed and what isn't checked](V0.14.md). The version number is 0.14.0.

- **Local checks on Linux** at 3b3e54c: Python 4,918 passed, none failed.
- **Packaged programs for Windows and Linux** at 78445e2 (run 53198437904): built, updated, taken back, and moved to another folder with a program's configuration still right.
- **Mac:** two faults found and fixed. Looking ended Jester, and its own bar took the keyboard from the program a task was using. At 3b3e54c looking, clicking and typing worked on GitHub's Mac without a failure (run 53199582284), and the tests and the packaged app passed (run 53199582389).
- **GitHub's machines** at fc76f40: Python on Windows and Linux, the Mac tests and app, and the runs with the real programs on Windows 11, Windows Server and macOS passed. Windows and Linux programs passed at e342971, Android at 2f5782c; neither has changed since.

**0.14.0 is published** (2027-01-02, tag at d1a5103), with files for Windows, Linux, Mac and Android. All tests and builds for the tag and on `main` passed on GitHub's machines.

Checked on the published files, on Linux: all nine match their SHA-256 lists, and GitHub's proof names commit d1a5103 and the tag v0.14.0. The Android app has the certificate of the earlier releases and says 0.14.0. All 19 links in the notes open. Both Python packages install into an empty environment. The programs from the `.deb` and the `.tar.gz` pass their self-test on a virtual screen, and the connector from the `.tar.gz` lists its 18 tools.

**From 0.13.0 to 0.14.0 inside Jester**, clicked through on Linux on a virtual screen: 0.14.0 was found, ready after 8 s, running after 5 s more. Going back took 5 s and left exactly the files of 0.13.0. The settings file didn't change.

Not checked: an update on Windows, a Mac or a phone, and the Windows and Mac files beyond what their builds do and a look inside.

## 2027-01-02 UTC — External agents: two faults from a real Windows PC

The first report of 0.14.0 from a real PC (Windows 10, 1366 × 768): Manage opened with every line squashed, and the entry of an older Jester wasn't replaced. Fixed at 2f2f0ea, published as 0.14.1.

- **Squashed:** came back every time here with Look again, then Manage. The card kept its old height because of how it was taken out of the list. The new test fails on 0.14.0 and passes now, and 440 random clicks through the page found nothing squashed.
- **Old entry:** an entry in a project folder's own file counts first for Codex and Claude Code, and 0.14.0 never looked there. Whether that was the case on the reporting PC isn't known.
- **Checks:** 4,928 Python tests passed on Linux, and the Python tests on Windows and Linux on GitHub. The real Codex and Claude Code on Windows 11, Windows Server and Linux used the old entry in the folder before the one click and the new one after it. Repairing a double entry took one click with all five programs on both Windows systems.
- **Mac:** the real Codex and Claude Code used the new entry in the folder after one click there too, and a double entry took one click with all five programs.
- **A test that was too tight:** `test_the_first_one_still_answers_if_it_is_quicker_and_then_the_second_comes_later` failed twice on GitHub's Mac, once at 2f2f0ea and once at 1db9fcf, and passed once. It allowed 0.1 s; with 0.15 s added to each wait it fails on Linux too. It now has 0.6 s and still fails if Jester stops waiting longer for a second model. Jester itself is unchanged by this.
- **From 0.14.0 to 0.14.1**, the swap on Linux with the published 0.14.0 and the build of 1db9fcf: 4.4 s, opened, settings kept. Going back left exactly the files of 0.14.0.

**0.14.1 is published** (2027-01-02, tag at 5bd07e5), with files for Windows, Linux, Mac and Android. All tests and builds for the tag and on `main` passed on GitHub's machines.

Checked on the published files, on Linux: all nine match their SHA-256 lists, and GitHub's proof names commit 5bd07e5 and the tag v0.14.1. The Android app has the certificate of the earlier releases and says 0.14.1. All 19 links in the notes open. Both Python packages install into an empty environment. The programs from the `.deb` and the `.tar.gz` pass their self-test on a virtual screen. The connector lists its 18 tools, and answers an old entry by naming the button to press.

**From 0.14.0 to 0.14.1 inside Jester**, clicked through on Linux on a virtual screen: found, ready after 8 s, running after 4 s more. Going back left exactly the files of 0.14.0. The settings file didn't change.

Not checked: an update on Windows, a Mac or a phone, and the two fixes by hand on a real PC.

## 2027-01-02 UTC — Connected programs know what they can do (published as 0.14.2)

The user confirmed 0.14.1 on their own Windows PC and showed a chat in which Codex had to be told to use the cursor and the live view. Causes found in the code, each with a test that failed before:

- The words Jester gives a program at the start never said “cursor” or “live view”, and `jester_info` listed settings without saying what they allow. Both do now.
- `jester_window` compared only the name of the process. Store programs all run in `ApplicationFrameHost`, so Calculator was never found.
- Nothing could show the desktop. `show_desktop` does, and the view then says that it is the desktop.

**Asked a real model** (gpt-5-mini over OpenRouter, 6 questions, first tool only, nothing carried out, two rounds, 0.023 USD together). With the words of 0.14.1 it answered “can you see my screen?”, “can you click on things yourself?” and “can you send me a screenshot?” by saying that it couldn't or only with permission. With the new words it chose a Jester tool for all six in the second round, and `show_desktop` for minimizing everything. The first round still had one “only if you allow it”; a sentence was added for that, and one clause was changed afterwards. This is one model and a small sample; Codex's own model wasn't asked.

**Real screens**, over the real connector without a model: listing, minimize, restore, show the desktop, seeing that it is the desktop, and back. All passed on Windows 11 with the Store Calculator, on Windows Server 2025, and on Linux. On a Mac (macOS 15) “show the desktop” left one of three programs open at 7ae0658: hiding the one in front brings up the next. Since 184920a it is asked again; on the repeat all three were hidden in 0.6 s. That repeat showed a second fault: with everything hidden, a Mac makes Jester itself the program in front, and Jester then refused to show the whole screen. It shows it now, with its own windows painted over and nothing read from them. On the third run (a7fc902) that worked, but the Calculator didn't come back, as it had in the two runs before: macOS refused the one request for the front. Jester now shows a hidden program first and goes on asking for up to 1.5 s. On the fourth run (0bfca6b) every step passed there, with the Calculator hidden and brought back five times in a row.

Full suite on Linux at 7ae0658: 4,938 passed. For 0.14.2 with the second Mac fix: 4,940 passed at a7fc902, 4,942 with the third one. At 184920a the python tests passed on GitHub, real Windows included.

**0.14.2 is published** (2027-01-02, tag at 0bfca6b), with files for Windows, Linux, Mac and Android. All tests and builds for the tag passed on GitHub's machines, the Mac's 4,876 tests included. On `main` the Mac tests were cancelled before they began, because GitHub had no free Mac; they were started again.

Checked on the published files, on Linux: all nine match their SHA-256 lists, and GitHub's proof names commit 0bfca6b and the tag v0.14.2. The Android app has the certificate of the earlier releases and says 0.14.2. All 19 links in the notes open. Both Python packages install into an empty environment. The programs from the `.deb` and the `.tar.gz` pass their self-test on a virtual screen. The connector lists its 18 tools and gives the new words at the start.

**From 0.14.1 to 0.14.2**, on Linux: the published 0.14.1 says that 0.14.2 is out. Its replacement step, run from the command line with the published files, took 3.8 s, and the new version opens. Going back left exactly the files of 0.14.1. The settings file didn't change. The buttons for it weren't clicked through this time.

Not checked: an update on Windows, a Mac or a phone, and whether Codex's own model now uses Jester without being told.

## 2027-01-02 UTC — Task Manager, and “what makes my laptop slow?” (prepared as 0.14.3)

The user's Codex used Jester 0.14.2 without being told how: it opened Chrome, made a tab, minimized it and came back. Asked what slows the laptop down, it opened Task Manager and could only say that its details weren't shown. `bench/admin_lab.py` repeats that on a real Windows (workflow `admin-lab`): Task Manager with administrator rights, Jester at an ordinary program's level. With 0.14.2 it showed the same answer, and why:

- Windows refuses Jester's request to minimize or restore such a window. Task Manager stayed minimized, Jester said “Opened Task Manager”, and there was neither a picture nor a control. The command of the window's own title bar is let through; Jester uses it now.
- A click or key there is lost without an error, and Jester said “1 step done”. It now asks Windows first whether its input would arrive, and says that it wouldn't. While such a window is in front, the mouse doesn't move anywhere, also not over other windows.
- The program wasn't told why there are no controls. It is now, always with a picture unless it asks for none.
- Even a visible Task Manager can't be sorted or switched by Jester, so it seldom answers the question. `jester_load` does, without opening anything.

**On real Windows** (Windows 11 on ARM and Windows Server 2025, GitHub's machines): look, key, click, minimize, open again, show the desktop, restore and close all behave so. With two busy programs and one holding 700 MB, `jester_load` put them first with the right share of the processor (49.5 of 50 percent), and the memory in use agreed with Windows itself (3.7 GB).

**Asked a real model** (gpt-4.1-mini over OpenRouter, 3 questions, nothing carried out, 0.003 USD): for “can you check whats slowing down my laptop??” it took `jester_observe` with the words of 0.14.2 and `jester_load` with the new ones. One model, once; Codex's own wasn't asked.

On a fresh Windows 11 a dialog of Windows itself stayed in front after “show the desktop”, and Jester said “The desktop is in front”. It now says that a window is still there.

Full suite on Linux: 4,953 passed. Not checked: this on the user's own PC, and `jester_load` on a real Mac beyond its test.

**0.14.3 is published** (2027-01-02, tag `v0.14.3` on `b29aadd`). Before that, on the same code: 4,887 tests on GitHub's Mac, all tests on Windows and Linux, the Windows labs on both machines. The lab with the real programs on a Mac didn't run: no free machine.

Checked on the published files, on Linux: all nine match their SHA-256 lists, and GitHub's proof of origin names this tag and commit. The 19 links of the notes open. The APK has the same signing certificate as 0.14.2. The archive and the .deb pass their self-test (18 of 18), the wheels install with pip and offer `jester_load`, and 0.14.2 updates to 0.14.3 and goes back with the same files and settings.

Not checked: an update on Windows, a Mac or a phone, and the new tool with the user's own Codex.

## 2027-01-02 UTC — 0.14.3 on the user's PC (after it, not released)

On their Windows laptop the same Codex conversation knew `jester_load` from `jester_info` and didn't have it: still 18 tools. Jester sends `notifications/tools/list_changed`; Codex only logs that (openai/codex issues 10105, 33266, 35583), so its conversation keeps the old list. Jester can't change that. `jester_info`, and a look at Task Manager, now say what the user has to do.

With Jester opened by “Run as administrator” Codex read Task Manager and named the cause: 5.2 of 5.8 GB of memory in use. That is the user's own trial. Programs opened by such a Jester get the same rights, so the page says it while it lasts. `jester_load` itself hasn't been tried by their Codex yet.

## 2027-01-02 UTC — the whole computer, a guide for a stuck agent, and a recording (prepared as 0.14.4)

- **Restart as administrator** (Tools → External agents → Manage, Windows): `elevate.py`. On GitHub's windows-11-arm and windows-2025 the other Jester started after the first had ended, with the same settings. Windows' own question isn't shown there, because those accounts are administrators already: **not checked**.
- **Tools, Settings and setup windows** have minimize and maximize, and fit the part of the screen that the taskbar leaves free (`widgets.py`, tests).
- **Guide**: `spec/agent-guide.md`, on GitHub and through `jester_info` with `guide: true`. **Report**: `jester_report` opens a window for the user; nothing is sent by Jester. An agent's click on any window of Jester is refused; tried in the lab on both Windows machines.
- **One big task by the real Claude Code**, recorded: [all six tries](PHASE-6.md#one-big-task-recorded). It found these faults of Jester, fixed here, each with a test: Calc's table of 2,147,483,647 cells froze Calc; Enter and the Format menu in documents were asked about; the same key twice in a moment arrived once; an empty shape made the overlay black without a compositor. And as another user: a folder that isn't yours in `XDG_DATA_DIRS` stopped every app from opening.

**0.14.4 is published** (2027-01-02, tag `v0.14.4` on `aaba44d`). On that commit: 4,993 tests here on Linux; GitHub's tests on Windows, Linux, Mac and Android; the administrator lab and the labs with the real programs on both Windows machines.

Checked on the published files, on Linux: all nine match their SHA-256 lists, and GitHub's proof of origin names this tag and commit. The links of the notes open. The APK has the same signing certificate as 0.14.3. The archive and the .deb pass their self-test (18 of 18), the wheels install with pip and have the guide and `jester_report`, and 0.14.3 updates to 0.14.4 and goes back with the same files and settings. The Windows and Mac files weren't opened by hand.

**Open, found by the lab on a Mac:** once, right after “show the desktop”, a look at the screen named `loginwindow` as the program in front and no desktop. The next steps worked. Nothing in 0.14.4 touches this; 0.14.3 had no Mac lab run to compare with. The same name is there when a Mac is locked, so it can't simply be called the desktop.

## 2027-01-02 UTC — No ChatGPT models after signing in (prepared as 0.14.5)

- Reported from a real Windows PC on 0.14.4: signed in, the list of models empty, “couldn't be listed yet. Press Test beside it”.
- **Was it the update?** `git diff v0.14.3 v0.14.4` changes nothing in the sign-in, the providers, the catalogue or this window's logic. Jester's request is the one OpenAI's guide describes today. What OpenAI answered on that PC isn't known: Jester kept the reason to itself. Since December people with paid plans report `403 subscription_sharing_user_not_eligible` in other apps too.
- **Jester's own faults**, each with a test that failed on the 0.14.4 code: Test threw the models away; the reason was never shown; no second try after a short failure, and none for a day; an unexpected error in another provider's list, or a list file that Windows had open, lost the ChatGPT models too.
- All local tests passed (5,011). Windows drawn at 1366×768 with a pretended refusal and a pretended list.
- **Open:** a real ChatGPT plan, and the reason on that PC.

**0.14.5 is published** (2027-01-02, tag `v0.14.5` on `a97e3b8`). On that commit: 5,011 tests here on Linux; GitHub's tests on Windows, Linux, Mac and Android. Two Mac runs are marked as failed, on `main` and on the working branch: GitHub had no free Mac for one of their two jobs. Each job passed on this commit in another run.

Checked on the published files, on Linux: all nine match their SHA-256 lists, and GitHub's proof of origin names this tag and commit. The 20 links of the notes open. The APK is 0.14.5 (1405). The fix is in the Windows, Mac and Linux programs. The archive and the `.deb` pass their self-test, and 0.14.4 updates to 0.14.5 and goes back, with the same settings.

**Open:** the Windows installer and the Mac app weren't started by hand, and a real ChatGPT plan is still untried.

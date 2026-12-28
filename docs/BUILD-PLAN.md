# Jester build plan toward 1.0

## How to resume

Read this document and [the progress log](BUILD-STATUS.md) first, along with the latest user direction. In the original workspace also read /workspace/JESTER_HANDOFF.md for decisions, previous incidents and measurements. Run `git status -sb`, `git log -5 --oneline` and `git diff`. Confirm the branch, check for running tests and saved output, and resume the first unfinished checkpoint. A compacted conversation does not reset the build.

Record the baseline, branch, working files, decisions, raw evidence, failures, completed checks and next action in BUILD-STATUS.md at each checkpoint and before changing phases. Commit checkpoints separately from unrelated work. Preserve user changes. Update the external handoff as well. If evidence is missing, mark the check pending. A passing simulated test cannot close a physical device check.

This is the seven-phase product plan. Versions are tentative and may span multiple increments. Continue through all phases without waiting for a prompt between phases. Track missing hardware evidence separately. Codex owns platform work too. [The original platform brief](CLAUDE-CODE.md) is a checklist only. Merging, tagging and publishing are separate decisions.

## Constraints across phases

- Keep everyday commands fast on modest Windows laptops. No resident model, capture loop, additional listener or polling for disabled features. Show unsupported options with reasons and keep a cheaper fallback.
- Preserve model choice, explicit data boundaries, local credentials, spend limits, physical approvals, Show Me, pause, manual takeover, scoped stops and global stop. Never silently repeat actions after cancellation. Fallback must not expand permissions.
- Compare identical workloads on a pinned baseline and candidate. Record revision, platform, runtime, hardware, flags, warmups, attempts, timing boundaries, p50, p95, process CPU, memory, errors and correctness. Include model requests and spend when relevant. Separate synthetic, physical and live provider tests.
- Keep sanitized raw per-trial data with a reproducible method. Never record prompts, audio, screenshots, credentials, private filenames or personal identifiers in timing exports. Include unsuccessful outcomes. Link measurements in release docs and the website when publishing. Real demonstrations should be uninterrupted captures with no narration or edits.
- For each increment record rollback options. Reject a speed gain that breaks behavior. Recheck cold and warm paths and measure the work deferred to first use.

## Phase 1. Responsiveness and reliability

### 1A. Instrument and establish a baseline
Inventory the existing desktop measure command, task stats, voice timings, Windows benchmark and profiling hooks. Fill gaps in startup and common interaction measurements with an offline, repeatable runner. Measure process launch to visible pill, first and warm command bar, idle private memory and CPU. Distinguish UI event processing from actual display and post-transcript time from speech latency. Keep profiling overhead off ordinary paths.

### 1B. Reduce measured overhead and expand safe local execution
Profile imports, setup and command dispatch. Defer optional work or eliminate repeated work where traces support it. Expand exact local commands with zero planner requests, conservative parsing and clear fallback on ambiguity. Measure before considering native code or connection reuse. Protect foreground focus and exactly-once handling of Explorer, Chrome and ChatGPT. Preserve blocked applications, corrections and language support.

### 1C. Device and reliability pass
Exercise typed, talk-key and hands-free paths, errors, denied permissions, unavailable models and repeated commands. Check startup, listening, transcript, route, first visible response, provider wait, action and completion timings separately. Compare installed Windows portable builds on Pentium and a modern PC when available. Recheck Linux and macOS compatibility and Android if shared behavior changes. Document unverified devices. Keep an ordinary local fallback if advanced paths fail.

Candidates for measurement, not promises: under 50 ms local dispatch after transcription, 100 ms pill feedback, 50 ms warm bar, 500 ms from speech end to a common action, 1.5 s to the pill and 1% of one idle core. Exit with reproducible measurements, passing behavior tests and a list of remaining bottlenecks. Hand off to Phase 2.

## Phase 2. Intelligent orchestration

Start with the bounded read-only browser team. Build a labeled routing set covering ordinary comparisons without magic words, multi-city lead research, single commands, multilingual requests, ambiguity, negation, private data, mixed actions and follow-ups. Compare current local rules with a cost-aware router. Keep clear commands local. Plan independent steps and dependencies only when worthwhile. Share budget and cancellation across workers, recheck eligibility and report incomplete evidence. Keep writes behind separate approvals.

Exit with routing accuracy, false launches, missed delegations, successful completion time, total calls and cost versus single-agent and manual Swarm baselines. Fall back to a single agent under uncertainty. Begin capacity checks from Phase 4 before increasing concurrency.

## Phase 3. Parallel desktop work

Prototype independent application queues with a single owner for physical input. Isolate browser sessions where supported. Serialize conflicting writes, detect stale windows and pause on user takeover. Keep agent cursors informational. Add progress, cost, pause, individual cancel and stop-all in the pill. Prototype native background operations on supported Windows controls first.

Test the user's scenario with public Maps research, an independent Firefox request and a separate approved spreadsheet operation. Verify focus, no cross-window typing, no duplicate effects, completion after interruptions and safe fallback for hidden canvases. Exit with a per-platform compatibility matrix and comparison against sequential work. Disable unsupported paths.

## Phase 4. Adaptive capacity throughout the build

Keep existing static protections from Phase 1 onward. Before widening worker access measure CPU, available memory, battery, competing work, responsiveness and provider performance at admission and during active work. Compare economy, balanced and higher-capacity policies on real hardware. Reduce new admissions under pressure, queue remaining work and avoid oscillation. Preserve active approvals and explain disabled options. Avoid idle polling.

Exit with pressure and recovery tests, hardware-specific evidence and an override to reduce resource use. Retain existing conservative limits until measured replacements are justified. Continue to Phase 5.

## Phase 5. Setup and distribution

Simplify first launch for free providers, user keys, compatible servers, supported subscriptions and local models. Show what leaves the device, resource needs and likely costs. Make verified local model downloads optional and recoverable. Validate credential storage, offline startup, provider fallback, installer signing, update authenticity, rollback and upgrade paths. Do not depend on unofficial subscription access.

Exit after clean install, upgrade and removal checks with keys and preferences preserved as intended. Document signing or packaging gaps by platform. The older proposed release sequence put MCP before onboarding. Use these phase numbers as the working order unless priorities change.

## Phase 6. Integrate external agents

Design an opt-in inbound MCP server distinct from Jester's current MCP client. Expose narrowly scoped inspection, task submission, status and cancellation. Authenticate locally, restrict sessions, redact observations, serialize desktop control and preserve physical approvals and shared accounting. Keep it off by default.

Exit after real local client interoperability, cancellation, revocation, denied actions, isolation and idle overhead checks. Document allowed operations, data flows and how to disable it.

## Phase 7. Personal intelligence

Evaluate optional speaker recognition, camera, offline Android models, calendar and notification routines, contextual reminders, shared history and workflow learning. Seek separate consent for each sensitive data source. Provide local storage, expiry, export and deletion. Voice identification cannot substitute for approval. Test mistaken activation, battery cost, lock screen, offline behavior and revocation before expanding access.

## Release readiness for 1.0

Run the regression matrix and accessibility, privacy and independent verification checks. Compare real applications and standardized interactive tasks with identical conditions. Record task failures, latency, resource use, cost and model versions. Verify packaged downloads, checksums, installation and docs on supported platforms. Publish only with authorization. Keep provisional targets and earlier measurements separate from verified release results.

# Archived platform checklist for Jester

**Superseded.** Codex is now doing this work on feature/jester-next. Do not launch a second implementation from this historical brief. See BUILD-STATUS.md for the current checkpoint.

Start work immediately on the separate platform branch. Continue through the work packages below without pausing for the other branch. Your half is native platform implementation, device testing and distribution. The other branch owns Python orchestration, desktop scheduling, runtime capacity, desktop setup, MCP and the desktop personal features. Do not change its checkout.

## Start safely

The shared base includes Phase 1 at f4df8fb78a511986ac03925d7f1b48ed21e5546e and this document. The branch is `feature/claude-platforms`. In the original workspace use the prepared worktree at /workspace/Jester-platforms. In another clone of Projectmonetspace/Jester use the supplied jester-platforms.bundle with the v0.9.0 commit 56cb348ce5cc19ef8ce74c69154c795baae43a8c already present. From the clone, use these commands only for initial setup. Adjust the path of the bundle if necessary.

```sh
git bundle verify ../jester-platforms.bundle
git fetch ../jester-platforms.bundle refs/heads/feature/claude-platforms
git worktree add -b feature/claude-platforms ../Jester-platforms FETCH_HEAD
cd ../Jester-platforms
```

If the branch already exists, inspect `git worktree list` and resume its checkout. Never reset an existing branch. Read docs/BUILD-PLAN.md, docs/PHASE-1.md, docs/BUILD-STATUS.md and the latest docs/PLATFORM-STATUS.md if present. Record your own checkpoints in docs/PLATFORM-STATUS.md. Treat the shared status as a historical snapshot. Do not rely on absolute paths surviving a transfer.

## Scope and ownership

Own android/, packaging/ excluding release notes, bench/platforms/, docs/platforms/, docs/PLATFORM-STATUS.md and docs/data/platforms/. Keep changes to these paths. Put proposed changes outside them in an interface note for integration. Keep Android wire formats compatible with the current PC. Never include credentials, screenshots, audio, user data or private filenames in results. Do not push, merge, tag, release, publish, spend money, install system services, change persistent machine settings or access personal accounts. Work in isolated profiles with simulated providers and disposable test applications. Use physical devices only where available and authorized. Use signed release keys only via the existing authorized release pipeline. No signing keys are needed for this assignment.

## Build order and acceptance checks

1. **Windows and Mac responsiveness.** Implement a repeatable portable A/B runner under bench/platforms/ for v0.9.0 and the candidate. Invoke each package's jester-cli measure in fresh temporary homes, alternate order, parse the JSON result and retain per-run timings and errors. Test malformed output, timeout, cleanup and missing binaries. Separate first start, warm command bar, first action, speech end, provider wait, CPU and private memory. Follow docs/PHASE-1.md for physical checks. Include the faster US Chrome miss, blocked and missing windows, corrections, stop, and exactly one minimize per target with zero launches. Do not claim an installed Windows result from a Linux source run.
2. **Android paired research and control.** Inspect WebVoice.kt, Together.kt, TaskRunner.kt and ComputerScreen.kt. Preserve existing protocol, explicit opt-in, hardware gating on the PC, manual commands, cancellation epoch, approval ownership and Show Me. Extend paired routing tests for plain two-subject comparisons, mixed requests, corrections and unsupported languages. Keep uncertain requests single. Make status and single-task cancel clear while another task continues. Test stale results, disconnects, background restrictions and reconnection. Document any Python routing parity gaps and do not silently widen remote privileges.
3. **Device capacity.** Benchmark Android memory pressure, low battery, offline use and concurrent paired tasks. Implement local checks on admission and active lifecycle transitions for optional heavy features. Show a reason when unavailable. No idle polling. On Windows compare Pentium against modern hardware if present. Retain the existing static gates. Record unavailable hardware separately.
4. **Distribution.** Exercise clean install, update, rollback, offline startup and uninstall in disposable environments. Improve package self-tests for missing assets and invalid update artifacts. Verify manifests and document signing gaps. Never replace release assets. Include Android setup for supported free, key and local providers with explicit data boundaries and fallback.
5. **Android personal features evaluation.** Evaluate local models, offline reminders and privacy controls. Prototype only consented, reversible features behind default-off settings. No new sensor permissions by default. Test revocation, lock screen, battery impact, export and deletion. Record unsupported capabilities with evidence.

## Evidence and completion

Use the repository's existing gradle wrapper and the test commands from .github/workflows for the relevant platform. Use a temporary home and a separate build directory. At each checkpoint commit only your changes locally and append baseline, branch, code paths, tests, failures, sanitized raw CSV paths, rollback and next action to docs/PLATFORM-STATUS.md. Include exact CPU, RAM, OS, build SHA, flags, warmup policy, sample count, p50, p95, cost and correctness. Keep failures in the data. If hardware is missing, finish independent packages and flag remaining checks. Return the branch tip, test evidence, compatibility notes and pending work. Leave integration and publishing to the owner.

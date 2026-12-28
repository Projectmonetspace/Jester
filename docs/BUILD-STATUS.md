# Build status and resume checkpoint

Read [BUILD-PLAN.md](BUILD-PLAN.md) and the external handoff before resuming. Record checks here even when they fail.

| Phase | State | Next dependency |
|---|---|---|
| 1. Responsiveness | 1B implemented | Verify paired timings and 1C device coverage |
| 2. Orchestration | Planned | Phase 1 timings and regression set |
| 3. Desktop workers | Planned | Routing and resource admission |
| 4. Capacity | Planned across phases | Physical device measurements |
| 5. Setup | Planned | Verified package and model requirements |
| 6. Inbound MCP | Planned | Stable controls, identity and approval model |
| 7. Personal features | Planned | Permissions and privacy controls |
| 1.0 validation | Planned | Cross-platform evidence |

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

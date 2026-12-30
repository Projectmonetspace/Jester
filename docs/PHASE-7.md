# Personal features and data boundaries

In Settings → Behaviour, enable **Context reminders** to try “Remind me when I mention groceries to bring a bag”. When a submitted task includes the whole phrase, a generic notice appears. Ask “show my reminder” to display and consume the next ready reminder in the pill. The note is never executed, spoken as a reply or attached to a planner request by this feature. The original task that mentioned the topic still runs normally. Speech recognition can use a remote provider and anyone able to use the unlocked app can request display. Avoid sensitive details. No speaker or lock-screen identity check is implied.

Turn the setting off to stop matching and reading. “Forget reminder about groceries” still works when off. Up to 30 entries are kept for seven days from creation, filtered and pruned on next access. Expired data may remain on disk until accessed. Storage follows Jester's vault settings and can be plaintext if encryption is off or unavailable. The command bar omits reminder commands from its history. No syncing with paired devices. Close the running app before using CLI maintenance to avoid competing writes.

- `jester memory export-reminders new-file.json` creates an explicit plaintext copy, refusing to replace existing files. Protect and delete exports separately.
- `jester memory clear-reminders` asks before clearing local entries. Disabling the feature alone preserves entries until expiry or deletion.

## Test record

902e6c7. Linux Python 3.12, same host as Phase 1. [Raw samples](data/phase7-reminders.csv) from `python bench/reminders.py --out trial.csv`, 21 batches of 100 negative checks per condition, alternating order, batch zero warmup. Timings cover the guard and optional match, including reads from disposable local storage. No mic, keychain, encryption, model, positive writes or network. The full suite ran concurrently. No inference about battery, cold load or physical devices.

| Mode | Median µs per check | p95 of batch means µs |
|---|---:|---:|
| Off, no reads | 0.363 | 1.144 |
| On, missing file | 6.867 | 8.810 |
| On, 30 topics | 92.156 | 122.062 |

Focused tests cover no matching when disabled, whole words, duplicate topics, one consumption under simultaneous reads, expiry, sensitive words, explicit deletion, export collisions, corrupt data, command history and a simulated foreground task. To roll back, export or clear first, turn the option off, then revert 902e6c7. Old versions ignore the new data file.

## Evaluation of further sources

| Candidate | Decision for this build | Evidence needed before expansion |
|---|---|---|
| Speaker identification | No voiceprints. A voice match cannot authorize actions | Separate enrollment and revocation, replay and mistaken speaker trials |
| Camera | No sensor permission or capture | Per-use consent, camera indicator, lock and cancellation tests |
| Android offline inference | Keep existing paired path separate | Measured memory, thermal, language and battery limits on Android |
| Calendar and notifications | No background reading. Use existing explicit schedules | Per-source grants, redaction and revocation during work |
| Shared history | Keep reminders device-local, independent of existing shared facts | Per-device consent, deletion propagation and conflict tests |
| Workflow learning | Keep user-authored skills. No passive recording | Preview, edit, approve, expire and remove learned steps before execution |

These are design assessments. No additional sensors, calendar integration, background monitors or biometrics shipped in this branch.

## Reviewable workflow suggestions on the 1.0 branch

d100226 adds **Tools → Skills → Suggest repeated workflows until Jester exits**. Default off. This covers successful local foreground Act tasks. After the same task with the same supported guide steps twice, Jester offers a generic reminder. Choose **Review suggestion**, inspect the exact request, edit the steps, remove private information and give it a distinctive name. Cancel keeps the draft. Discard removes it. Turning the option off clears suggestion state. Nothing starts automatically. Saved skills continue using the normal skill matching rules and approval checks. Select the skill and use Delete to remove it.

The suggestion tracker stores up to 12 session-only fingerprints and one draft in RAM. It never records input events. It accepts 2–25 successful app launch, named click, scroll or hotkey steps. It skips typed content, tool calls, explicit approval steps, detected secrets, external requests, scheduled jobs, task continuations and already matched skills. It can miss real repeats, and labels or requests can still include personal information. Existing logging and manual last-task skill capture are separate. Approved skills persist locally under Jester's vault settings and can be included in planner requests. No cross-device learning or new background service.

129 focused checks passed including a real agent loop with a simulated screen and scripted provider, no extra calls, editable Qt review, refusal to overwrite a name, revocation, save and delete. [Raw local benchmark](data/workflow-review.csv) from python bench/suggestions.py --out new.csv on Linux with Android tests running. One warmup and 20 alternating batches per mode, 100 synthetic completions per batch. Disabled branch median 0.017 µs per completion, enabled 885 µs (p95 1,430 µs, median process CPU 564 µs). Each enabled batch found 50 repeats. This isolates matching after a task, excluding UI, storage and execution. No idle timer or inference call.

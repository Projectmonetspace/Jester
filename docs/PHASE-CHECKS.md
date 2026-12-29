# Build evidence and remaining checks

Work in progress on `feature/jester-next`. The latest [build status](BUILD-STATUS.md) supersedes earlier notes. These checks are for local development builds. The published version remains separate. No release or website changes in this build.

| Phase | Evidence collected | Remaining checks before sign-off |
|---|---|---|
| 1 · Responsiveness | [Startup, local dispatch, synthetic voice, first use and failed attempts](PHASE-1.md). Avoiding a simulated tool wait helps local commands. The packaged Linux median startup was slower than the release baseline in two comparisons. | The US miss passed the synthetic retest. Check natural speech, cold startup variance and the 46.5 ms first bar sample. Run both portable builds with a real mic on a Pentium and a modern Windows PC. Check native Mac timing. |
| 2 · Automatic routing | [Labeled routing, cost, 9 real museum comparisons, gaps on Maps](PHASE-2.md) and [shared Android cases](PLATFORM-STATUS.md). The 91 shared cases include the original 51 examples. | Unseen corrections and languages, new local splits against live pages, full business listing counts. Never count a redirect as a useful result. |
| 3 · Parallel work | [Scheduling, status, cancellation, Firefox and workbook test](PHASE-3-4.md). One foreground input owner. | Windows UIA with real controls, takeover and conflicting operations. Maps did not deliver leads. Test the complete spoken workflow through an approved spreadsheet write. Real Mac and phone coverage outstanding. |
| 4 · Capacity | [Static protections, economy mode, active CPU and battery cooldown tests](PHASE-3-4.md#capacity), [Android optional warmup](PLATFORM-STATUS.md). | Calibrate resource thresholds on physical hardware, assess responsiveness and provider latency, and test sustained recovery on battery. Keep the Pentium exclusion and default-off parallel windows. |
| 5 · Setup | [Model destinations, offline checks, wheel install, replacement, rollback, removal Linux self-tests and verified model staging](PHASE-5.md), [development APK](PLATFORM-STATUS.md#android-development-apk-and-the-recording-rerun). | Version upgrades with keychain migration, authentic signed installers, platform-specific rollback and real large-file transfer and local inference. Preserve explicit model choice. |
| 6 · Inbound MCP | [Real client and official SDK tests](PHASE-6.md). One process per client, capability query, named minimize with local approval, scoped status and cancellation. | OS launcher checks passed on Linux. Shared runtimes, script identity, real physical consent and cross-platform testing remain open. Keep private stdio opt-in. Do not expose a network endpoint. |
| 7 · Personal features | [Local reminder tests, measured overhead, and assessment of other sources](PHASE-7.md). | Physical lock-screen and battery tests. Additional sensors and history sources remain disabled or unimplemented pending user consent and validation. |

## Integration results on 2026-12-29 UTC

| Check | Outcome | Limits |
|---|---|---|
| Linux through ec6378a | 3,606 passed, 36 skipped, zero failures in 313.62 s | Xvfb and offscreen Qt, Openbox, Chromium, XTerm and Vosk test recordings. Ten actions for other platforms, 25 Windows-specific cases and one real system voice case skipped. |
| Android through 014dd80 | 1,858 JVM and 54 release-variant app tests passed, zero skips | Robolectric Android 15. The separate 16 debug paired-device checks cover overlapping cases. No Android or spec changes since the development APK. |
| [Native Chromium delivery](PHASE-3-4.md#native-browser-clicks-on-linux) | 8/8 traced attempts after release synchronization. 10/10 in the subsequent socket comparison | Local fixture imposed a scripted click that did nothing. The subsequent native click reached the target once. |
| [Public-site reads](PHASE-3-4.md#background-reads-on-public-sites) | Both public pages passed the text checks in all 72 observations across both socket settings. Parallel medians about 49% lower with immediate sends | Already loaded pages. No navigation, model or end-to-end answer timing. |
| [Automatic research](PHASE-2.md#nine-live-trials-at-6815173) | All three automatic museum comparisons matched both expected answers. Across three modes, 8/9 matched | Earlier build, simulated hardware eligibility. All four separate Maps reads failed to obtain usable listings. |

Reproduce the integrated test run in the desktop development environment with the dependencies above, the extension test's Playwright browser and the test wake model configured. The command was `QT_QPA_PLATFORM=offscreen xvfb-run -a python -m pytest -q -rs --tb=short --durations=10 core/tests desktop/tests bench/test_packaged.py`. Inspect the skip list when reproducing. The Android [platform record](PLATFORM-STATUS.md) lists the Gradle setup, recording variables and APK verification.

## Reproduction and privacy

For Linux package comparisons use [bench/packaged.py](../bench/packaged.py), with a different output file for every attempt. See [Phase 1](PHASE-1.md) for the exact settings. This runner also accepts extracted Windows jester-cli.exe paths. It uses disposable Jester profiles. Use a dedicated test desktop. The measure command observes the desktop, and its timing file contains metrics only. Voice files are optional synthetic or prerecorded inputs.

For phones see [the platform record](PLATFORM-STATUS.md). Run the release matrix only in authorized environments. Keep credentials, real speech, personal screenshots and user directories out of timing data. The test harness uses a simulated provider or loopback for speech. The public museum comparison separately used an authorized hosted provider.

The list above is an engineering checkpoint. A hardware gap, a simulated control or a disabled feature is not a passing device test. Before proposing publication, repeat regression, accessibility, privacy, package provenance and live-workflow checks against the same revision. Include the original raw evidence, outcomes, failures, costs and limitations.

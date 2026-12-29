# Platform work in Codex

The active branch is feature/jester-next. All work is local. See [the current build log](BUILD-STATUS.md) and [the seven phases](BUILD-PLAN.md). The old platform worktree was never used for implementation.

## 2026-12-28 UTC · Paired phone routing

At f782274, Android WebVoice delegates public routing to a pure Kotlin matcher. It runs only after the phone checks Act mode, the connected computer's research status, pending requests, other tasks and draft state. Automatic requests carry an optional flag. A current desktop repeats intent checks, estimates affordability and applies its normal permission and capacity gates. Older computers may ignore the flag and still apply their existing research rules. Manual requests keep their previous format. Every running paired job now shows a labeled Stop button on the phone.

JVM checks used OpenJDK 21 and Gradle 8.14.3, no physical device. From android/ run `./gradlew --no-daemon --offline :agent:test` with cached dependencies. The first run completed 1,819 cases, 1,811 passed and eight skipped. All 57 [shared routing examples](../spec/fixtures/research.json) matched on the Kotlin JVM and Python. These include recognized public products, specific Hindi and Hinglish weather phrases, public business listings in two cities, mixed requests, negation and corrections. They are development examples. The test does not estimate performance on new languages or STT errors.

411 Python checks passed across paired connections, routing, schema and settings, including rejecting a mixed automatic request and an unaffordable request. At this checkpoint, the full Android app and TogetherTest still needed an Android SDK. No Android performance or real pairing claim. Revert f782274 to restore the older Android routing and UI.

## Android voice queue and pressure checks

The desktop and Android paths differ. On Android, ListenService scheduled both CloudSpeech.warm and transcription on one serial executor. An HTTP HEAD intended to open a connection early could occupy the executor after the user finished speaking. a729089 enqueues a single optional probe through the existing HTTP client with a two-second deadline, suppresses duplicates and cancels warmup when listening stops. The app samples power saving, temperature, battery and low-memory status at most once per 20 seconds of active speech preparation. It skips optional preparation under pressure or unknown battery charge while discharging. Ordinary transcription remains available. No idle polling, sensor permissions or model changes. Actual connection reuse can differ on real networks.

[Before](data/android-prep-before.csv) at 9c2e37c and [after](data/android-prep-after.csv) at a729089. Same Linux cloud runtime, Gradle 8.14.3, OpenJDK 21, a single-thread executor, synthetic 300 ms audio and MockWebServer on loopback. One trial with each delay per round. Alternating order. Round zero warmup. Six measured trials per condition. No provider, device, actual microphone or paid call. Measured from queuing audio after the server saw HEAD until receiving the expected synthetic transcript. Includes one POST and omits speech endpointing, physical device pressure sampling, routing and any desktop action. The server delays only the HEAD response headers. A pending HEAD may cause the POST to use a separate connection, so compare the same delay across revisions.

| Imposed HEAD delay | Before p50 / p95 ms | After p50 / p95 ms |
|---|---:|---:|
| None | 91.43 / 98.32 | 90.38 / 98.11 |
| 350 ms | 398.10 / 406.17 | 9.62 / 12.15 |

All 28 attempts, including warmups, had the expected response and request count. Nearest-rank p95 with six samples is the maximum. The service checks and callback ownership are separate from the timing fixture. The agent suite at the second checkpoint reported 1,822 tests, 1,814 passed and eight skipped. Tests include one in-flight probe, stop, battery boundary, charging, power saving, low memory, heat and unknown battery. Revert a729089 to restore the prior queue behavior.

Reproduce with an unused output path on each checkout. For the baseline use the test-only commit with unchanged agent code. Gradle may reuse previous results, so force execution.

```sh
cd android
JESTER_SPEECH_BENCH=/absolute/path/to/trial.csv ./gradlew --no-daemon :agent:test --tests dev.jester.agent.SpeechPrepTest --rerun-tasks
```

## App compilation and simulated pairing

Two attempts stopped at Gradle toolchain discovery. The first used a JRE. The second still resolved that runtime through the temporary JDK symlinks. The third used a complete matching OpenJDK 21 with its own Java home, Android 35 and Build Tools 34.0.0. The Android image matched the SHA-512 manifest checked in CI. From android/ with JESTER_PEER_SERVER set to the workspace Python and desktop/tests/peer_server.py, run `./gradlew --no-daemon :app:testDebugUnitTest --tests dev.jester.app.TogetherTest`. Initial app sources at 6d247b6, debug build. **16 passed, zero skipped**, including automatic comparison requests, corrections, scoped stops, pairing, lock state and disconnect behavior. This used Robolectric and the local Python peer. No physical phone, personal files, live microphone, hosted model or release key. The later shared routing changes require a separate build.

## Android provider disclosure and full simulation

014dd80 includes the Android changes used for this release-variant simulation. The privacy page previously listed only the first model for three roles. It now includes all configured providers for the planner, chooser, image chooser and grounder. Models lists those destinations and the spending policy, including the difference between zero for free-only and no cap. A custom server gets a generic label. Setup explains remote speech and separate server requirements. These labels describe possible destinations. They do not test a credential, verify a server's forwarding policy or guarantee actual spend. No added launch job or network call. Revert 014dd80 to remove the display changes.

On this Linux worker with a two-core quota and 8 GiB memory limit, Gradle 8.14.3 and JDK 21 ran `:agent:test :app:testReleaseUnitTest --continue` in 9m 56s with JESTER_PEER_SERVER set. 1,857 JVM cases passed, one prerecorded Vosk check skipped for missing fixture variables. All 91 Kotlin routing cases passed. All 54 Robolectric app cases passed without skips, including 16 paired tests, six Settings, four Models and nine voice privacy checks. This tests the release variant on a simulated OS. Physical interaction, store upgrade and signing remain separate.

## Android development APK and the recording rerun

014dd80, same isolated JDK and SDK as above. For `:agent:test --rerun :app:assembleRelease --continue`, set JESTER_TEST_VOSK to the Linux Vosk library, JESTER_TEST_WAKE_MODEL to the integrity-checked English model, JESTER_TEST_WAVS to desktop/tests/data and retain the Python peer. All **1,858** JVM tests passed with no skips, including the recorded wake, stop and conversational clips. These replace the earlier JVM count. The app's 54 simulated tests are separate.

The local release variant, built with an isolated debug keystore and JESTER_VERSION_NAME=0.9.0-dev, finished in 9m 5s including tests. R8 and lint completed. Build tools left two native libraries unstripped. No platform-tools or physical device. Archive CRC, APK Signature Scheme v2 via apksigner, the CI size limit, and `zipalign -c -p 4` passed. The initial 16 KiB alignment command used a flag unsupported by Build Tools 34.0.0. No 16 KiB compatibility claim.

| Local APK property | Result |
|---|---|
| Package / version code | dev.jester.app / 900 |
| Minimum / target API | 30 / 35 |
| Bytes | 4,364,872 |
| SHA-256 | `8300fc7b4f1fd5eda782d5540cdde95851f16c520088f7bddd050723aad9b52b` |

Use a disposable Android test profile or emulator without an existing Jester installation. The application ID overlaps the release, and a different signing key can prevent installation over it. Keep any existing installation and data intact. Verification of the development signature does not establish a trusted release, successful install or physical-device behavior.

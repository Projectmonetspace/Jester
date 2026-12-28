# Platform work in Codex

The active branch is feature/jester-next. All work is local. See [the current build log](BUILD-STATUS.md) and [the seven phases](BUILD-PLAN.md). The old platform worktree was never used for implementation.

## 2026-12-28 UTC · Paired phone routing

At f782274, Android WebVoice delegates public routing to a pure Kotlin matcher. It runs only after the phone checks Act mode, the connected computer's research status, pending requests, other tasks and draft state. Automatic requests carry an optional flag. A current desktop repeats intent checks, estimates affordability and applies its normal permission and capacity gates. Older computers may ignore the flag and still apply their existing research rules. Manual requests keep their previous format. Every running paired job now shows a labeled Stop button on the phone.

JVM checks used OpenJDK 21 and Gradle 8.14.3, no physical device. From android/ run `./gradlew --no-daemon --offline :agent:test` with cached dependencies. The first run completed 1,819 cases, 1,811 passed and eight skipped. All 57 [shared routing examples](../spec/fixtures/research.json) matched on the Kotlin JVM and Python. These include recognized public products, specific Hindi and Hinglish weather phrases, public business listings in two cities, mixed requests, negation and corrections. They are development examples. The test does not estimate performance on new languages or STT errors.

411 Python checks passed across paired connections, routing, schema and settings, including rejecting a mixed automatic request and an unaffordable request. The full Android app and its TogetherTest require the Android SDK and remain unverified. No Android performance or real pairing claim. Revert f782274 to restore the older Android routing and UI.

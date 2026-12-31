# When Jester can act during speech

## What works on Windows

In Settings → Voice, look for early app opening. Use Act mode, English and an installed app with an unambiguous name.
Hands-free uses this path with the on-device wake detector and a configured online transcription service. The talk
hotkey works with the command bar closed. The slim build can download the extra speech files from Voice.
The extended build includes them. On Windows, macOS and Linux, Pentium, Celeron and machines with fewer than four logical processors
skip this second decoder. Ordinary commands remain available.

For “Jester, open Chrome and search about transformer in LLM”, only opening Chrome can begin before the final text.
A local rule can dispatch it without DeepSeek. Jester waits for the final query before sending a search.
A correction can arrive after a window opens. Jester leaves that window alone and checks the full request again.
See [privacy](PRIVACY.md) and [parallel tasks](BACKGROUND.md#parallel-tasks).

## Where the time goes

Paths below are relative to [desktop](../desktop/jester_desktop/) or [core](../core/jester_core/).

1. **Capture and wake.** Desktop `listen.py` receives 30 ms chunks. The spotter checks at 0.9, 1.4 and 2.0 seconds of
   buffered speech. Final hands-free processing normally waits for 0.7 s of quiet, rounded to whole audio blocks.
   Core `wake.py` can recognize a complete, high-confidence named minimize command in that final wake check.
   The same goes for twelve harmless everyday orders, such as “new tab” ([how, and how well](PHASE-1.md#everyday-orders-by-voice-without-sending-the-sound)).
   For these there is no remote transcription or planner request. Connection warm-up may still occur.
   An uncertain match follows normal transcription. A clear final Windows command can still bypass the planner.
2. **Early path.** Desktop `early.py` feeds up to 120 ms at a time to local grammar and dictation streams for at most
   six seconds. Core `clauses.py` checks agreement, app identity, stability (100 ms) and a join such as “and” or “then”.
   A standalone name has a separate 500 ms stability rule. Desktop `ptt.py` checks for new blocks every 50 ms while
   the talk key is held. Its optional local transcription previews reprocess snapshots. Release starts final decoding.
3. **Dispatch.** Desktop `runner.py` checks the safety gate, idle state and sentence ID in `Session.begin_early`.
   `device.py` calls `launcher.py` without typing. The OS may take longer to show a window. `Session._take_early`
   and core `loop.py` reconcile the result with the final words. A matching successful open is reused.
   For an explicit supported browser search, the normal safety checks still apply before direct dispatch.
4. **General speech recognition.** Core `voice.py` sends a completed recording for online transcription. Local-only
   hands-free transcription also waits for a segment. Neither supplies an editable stream to the planner.
5. **Model actions.** Core `loop.py` builds a planner request from the final task and observation. With JSON streaming,
   `providers/router.py` passes deltas to `grounding/batch.py`. Its `BatchStreamParser` can yield a complete action
   before the entire response finishes. Other response styles may wait for completion. Never execute partial arguments.
   `providers/openai_compat.py` sends separate chat requests. It has no client-controlled KV cache that can append
   spoken words or retract a mistaken transcript on OpenRouter.

## Next steps for broader streaming inference

These steps are proposals. They do not run in the portable builds.

1. **Measure each boundary.** Extend core `stats.py` and desktop `measure.py` with monotonic times for wake,
   first stable phrase, dispatch, visible window, final transcript and first model action. Keep only timings and
   route names by default. Collect cold and warm p50/p95, missed openings, wrong openings, CPU time and peak memory
   on real Windows machines. Use the end of “and” as the start of the sub-second dispatch measurement.
2. **Deliver revisions.** In core `voice.py` define an optional streaming recognizer emitting sentence ID, revision,
   stable prefix, tentative suffix and final flag. Feed it bounded chunks in desktop `listen.py` and `ptt.py`.
   Reuse the existing local path first. Drop stale revisions, cancel on stop and fall back to final decoding on
   overload. Keep transient text local. Any new service receiving partial audio or text needs explicit opt-in.
3. **Negotiate cache support.** Add a separate optional session interface in core `providers/base.py` and
   `providers/router.py`. Pilot one local inference backend with proven prefill, checkpoint, truncate and release
   operations. Keep OpenRouter on the final-request path. Server prefix caching alone cannot guarantee those operations.
4. **Reuse only unchanged tokens.** In core `prompts.py` keep stable instructions and tool definitions ahead of
   changing text. Tokenize the full revised input with the backend's own tokenizer. Retain the longest identical token
   prefix and discard divergent tokens and speculative output. Invalidate on model, template, tool or observation
   changes. Isolate each job, cap memory and concurrency, and release on cancel, timeout or completion.
5. **Limit effects.** Route candidate app names through `clauses.py` and `Session.begin_early`. Require one
   installed target, the current sentence ID and the same safety checks. Keep searches, clicks, typing, tool writes
   and approvals behind the final transcript. Test revisions, duplicates, stale callbacks, barge-in and blocked apps
   in `desktop/tests/test_early.py`, `test_hands_free_privacy.py` and provider tests. Keep inference opt-in until
   repeated measurements show a latency win without degrading idle load or producing more false actions.

## Offline speech check

Run `python bench/windows_voice.py` in the desktop environment with the local Vosk wake files, espeak-ng and
ffmpeg installed. It synthesizes both minimize commands, negations, other verbs and continuations in two voices at
two rates. It reports shortcut coverage, wrong actions and the final local decode time. It cannot establish accuracy
for a real microphone or measure the silence interval, UI, network or Windows latency.

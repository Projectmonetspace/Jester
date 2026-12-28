# Desktop research routing

Automatic research remains opt-in. It requires Act mode, a resident session, a paired extension, Swarm, automatic Orchestrator and supported hardware. Existing manual Swarm commands take precedence. The new route works after text or voice transcription on the desktop.

- [Local splits](../desktop/jester_desktop/research_route.py) cover bare comparisons of recognized public products, specific Hindi and Hinglish weather questions and two-city public business listings on Google Maps. They save a coordinator planning call. The merge still needs a model. A request for 17 listings asks one worker for nine and the other for eight. Map visibility, coverage and the number of usable entries remain unverified. The short summary is unsuitable for bulk lead delivery.
- Ambiguous names, mixed actions, references to private sources and corrections should use the normal path. The rules are heuristics. They cannot guarantee classification or privacy. Unknown languages generally use the normal route.
- Admission estimates four worker calls and one or two coordinator calls, using 800 input and 200 output tokens per call at configured first-choice prices. This heuristic checks configured task and daily ceilings. Actual spend varies. The existing shared ledger enforces real reservations including remaining daily funds and fallback model charges. Worker permissions and cancellation stay unchanged.

## Measurements

[Before](data/routes-before.csv) at 56cb348 and [after](data/routes-after.csv) at b4fe0d2. Run `python bench/routing.py --root <checkout> --out <fresh-csv>`. Same Linux environment as Phase 1, Python 3.12.14. One warmup then 100 local eligibility calls for each of 51 labeled development examples. CPU and elapsed microseconds per call are included. No browser, audio, paid requests or model. These timings exclude budget, capacity and actual execution.

| Metric | Before | After |
|---|---:|---:|
| Correct decisions | 35/51 | 51/51 |
| False positives | 7/35 | 0/35 |
| Missed delegations | 9/16 | 0/16 |
| Median per-case mean, µs | 3.95 | 16.27 |
| p95 per-case mean, µs | 17.99 | 55.61 |

The classifier costs more CPU. It is only reached on eligible idle submissions. The set informed development. It cannot establish accuracy on unseen requests. The first focused run exposed an incorrect test attribute for the shared budget. After fixing the fixture, 96 tests passed. Next compare on independent prompts and matched real sites across single, manual pair and automatic modes, counting complete answers, calls, latency and spend. Disable automatic research in Tools to fall back. The paired Android parser remains a separate platform task.

## Nine live trials at 6815173

[Raw outcomes and spend](data/phase2-sites.csv). Real Chromium and the Jester extension read the [British Museum](https://www.britishmuseum.org/visit) and [National Gallery](https://www.nationalgallery.org.uk/visiting/plan-your-visit) pages. DeepSeek V4.1 Flash 1214 through OpenRouter. The same Linux host used Xvfb, a simulated foreground device and HUD, and simulated hardware eligibility in the test process only. No microphone. Two temporary browser profiles. The first ran three trials, the second six. No warmup trials were discarded.

Single used one background job for both usual Friday closing times in 24-hour format. Manual Swarm got one lookup per institution with the URLs, automatic research received the same two named URLs in a comparison question. Each mode was restricted to reading the two sites. Measurement starts at text submission and ends after the workers return. Excludes setup, pairing and browser startup. Counts use router reservations and the daily ledger delta. An exact match requires both names and both expected times (20:30 and 21:00) in the returned text. This does not verify which time was assigned to which institution.

| Mode | Median seconds, all trials | Median seconds, exact matches | Exact matches | Calls per trial |
|---|---:|---:|---:|---|
| Single | 12.070 | 10.732 | 2/3 | 6 |
| Manual Swarm | 7.582 | 7.582 | 3/3 | 5 |
| Automatic | 7.456 | 7.456 | 3/3 | 3 |

All nine reported success and read both domains. One single job missed the literal time check. Manual Swarm gives separate answers, automatic includes a merge. The two parallel medians are too close to rank from three trials. This exercises the existing named-URL route. The newly added local splits still need real outcome checks. The development-set score is separate.

### Maps evidence after live checks

[Four public Maps reads](data/phase3-maps.csv) at 6565cf6, one fresh Linux Chromium profile under Xvfb. A disposable client paired with Jester's extension. The harness used BackgroundDevice in read-only research mode to open Google Maps searches for bookstores in Pune and Mumbai. One sequential pair, followed by one concurrent pair. Read text up to three times with one-second waits if either search term was absent. All four first reads included both query terms. **None returned a Maps path.** No successful listings, model calls or spend. The pair times of 5.437 s and 2.179 s include cleanup and do not demonstrate completed work or a speed benefit. These trials did not run Firefox or write a spreadsheet.

At 824d9a7, the Maps route avoids a model merge. It checks each returned name and address against a nearby match in a nonempty excerpt from an allowed Maps path mentioning the city. This basic check can still mismatch neighboring listings and can miss legitimate spelling or domain variations. Address deduplication can collapse businesses at the same location. Missing rows leave the task incomplete. With no requested number, it checks one entry per city. The normal budget remains binding.

Local results over 450 characters are paginated in memory until the next research task or exit. Ask “research results page 2”. Remote oversized replies report incomplete. No export or contacting businesses. Controlled two- and fifty-entry tests, missing rows, duplicated addresses and redirect tests passed. Actual successful Maps delivery remains unverified.

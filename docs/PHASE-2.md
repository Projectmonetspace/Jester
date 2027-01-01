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

### Additional automatic routing checks

[34 new examples](../spec/fixtures/research_extra.json) were labeled before testing the router at a2c662e. It correctly classified 14/34, with 19 extra delegations among 24 single cases and one missed comparison among ten public pairs. At 4c7fca6, all 34 matched after tuning. The [first run](data/routes-extra-before.csv) overlapped Android compilation. Its timing and the [first rerun](data/routes-extra-after.csv) are retained separately. These examples now form a regression set. An eligibility match says nothing about whether a worker actually ran.

[Six alternating pairs](data/routes-extra-pairs.csv) followed after that build finished. Python 3.12.14, same Linux environment. Use a separate checkout of each commit with `python bench/routing.py --cases spec/fixtures/research_extra.json --root <checkout> --out <new-file>`, reversing order each round. The CSV adds round and order to the concatenated outputs. Each row measures 100 decisions after one warmup. No model, microphone, browser or spend. The 204 case means per revision produced the following results, using nearest-rank p95.

| Metric | a2c662e | 4c7fca6 |
|---|---:|---:|
| Correct across repeated inputs | 84/204 | 204/204 |
| Wall median / p95 in µs | 26.44 / 59.56 | 21.79 / 64.16 |
| Process CPU median / p95 in µs | 26.45 / 58.81 | 21.80 / 62.84 |

Median cost fell, while the wall p95 rose by 4.60 µs. This measures offline eligibility only. Additional checks cover common correction phrases, mixed actions, sensitive sources, repeated subjects, literal IP addresses and nonstandard URL forms. They cannot identify all private hosts, DNS destinations, intent or data. The single-agent fallback may itself use a hosted provider. Disable automatic research to avoid this classifier. The original set and the extra set both run on desktop and in the Android agent tests.

### Local Excel export on the 1.0 branch

65f8cda. Try “Find me 10 leads on Google Maps in Pune and Mumbai” with the existing automatic research prerequisites. If matching listings are available, open **Tools → Parallel tasks → Review Maps results for Excel**. Review the rows and select a new .xlsx file. Jester includes the city, name, street address and Maps source host. No query parameters, phone numbers, email addresses or independent official-site verification. Coverage reports shortfalls. The workbook is unencrypted. The choice expires when new team research starts. Paired requests cannot populate this export.

Jester generates a literal-text workbook in a background thread only on request. It checks the generated bytes by reopening them and refuses to replace an existing file. A crash or disk failure while writing can still leave a partial file. The in-memory check does not verify the business itself. See the Maps evidence limitations above.

71 focused checks passed including refusal to overwrite, cancellation, stale review, incomplete results, constant-string handling for formula-like text, and 2- and 50-row simulated team results. [Raw measurements](data/checked-listings.csv) from python bench/listing_export.py --out new.csv on Linux, Android tests running. Six synthetic two-city batches of 100 rows, all 600 rows matched a second read from disk. First export took 456 ms including library import. Five warm exports had median 38.35 ms wall and 36.06 ms process CPU. Median warm additional disk readback 44.57 ms. No provider or browser traffic. The 100-clinic Pune task, live Maps data quality, verification and automated document planning remain open.

## Previewing research and choosing a team size

f89f0f9. In **Tools → Parallel tasks**, enter a goal below Orchestrator and choose **Estimate time and cost**. This reads existing local settings and recent speed tests. It cannot start a browser, call a provider, enable a permission or reserve money. **Start research** remains an explicit request. The preview describes the model work in a proposed split. It does not determine whether the request qualifies for automatic research.

The estimate supersedes the fixed two-reader estimate above. A reader gets two model calls in this calculation, or one for a pre-read comparison URL. Listed comparisons get a final merge. The checked Maps route and explicit independent jobs need no coordinator. An unplanned split includes planning and merging. If three readers exceed the configured ceiling, the coordinator is asked for two and a larger returned plan is refused before opening tabs. If two are still over the ceiling automatic research is skipped. Existing per-call reservations, daily ledger and live hardware checks still apply. The estimate uses 800 input and 200 output tokens per call at first-choice rates. It excludes retries, real page lengths and remaining daily spend.

Model timing uses saved short probes from Settings → Models. It sums coordinator work and a single parallel reader path. The serial estimate uses the same number of reader calls plus a final answer at the ordinary planner's speed. If prices are known and the parallel estimate is at least as expensive and over 25% slower, ordinary desktop requests stay with the single agent. A paired automatic request receives a reason for not starting workers. No changes to selected providers. Missing probes leave timing undecided. These are estimates, not measured completion times. A 16-token test is a weak predictor of long answers and the 25% margin needs field validation.

[Raw local routing measurements](data/research-estimate.csv), python bench/research_estimate.py --out new.csv on Linux. Synthetic $5/$10 per million input/output tokens and a $0.04 cap, no stored probes or actual API calls. Round zero has one cold call per case. Ten subsequent batches of 100 calls each. Median warm time per decision in µs follows.

| First choices | Minimize Chrome | Product comparison | Maps | Named URLs | Unplanned comparison |
|---|---:|---:|---:|---:|---:|
| Same | 0.383 | 60.14 | 135.68 | 91.18 | 98.46 |
| Separate research role | 0.387 | 160.41 | 276.46 | 192.87 | 216.38 |

The first product comparison took 6.79 ms, including imports. This measures routing only. The initial three-reader rule missed four valid requests at the default $0.05 cap. After adding the two-reader ceiling, 114 checks passed including a plan above that ceiling. Broader semantic routing, measured dynamic role selection, real source verification and long dependency chains remain open.

### Choosing models from saved speed tests

[Setup](TRY-1.0.md#let-jester-choose-a-faster-model-for-a-research-role). Readers and coordinator each have an optional explicitly authorized alternative. Ordinary local commands and single-agent work are unchanged. With no alternative the selector returns immediately. The shared research budget and minimum hardware gates remain in force. The roles are fixed at job start. An earlier estimate may go stale if the user changes settings, reruns a test or a measurement expires.

The policy requires two distinct fixed names with the same provider ID, compatible advertised vision and JSON support, known token prices no higher on either side, and a short test taking at least 20% less time. Seven days is the freshness limit. Decision-only models and configured host routing tables are excluded. These checks cannot predict reasoning quality, per-request fees, real duration, provider routing, loads or answer length. A short response to a fixed prompt is a hint. Pinning a role replaces its fallback chain and a failed call may end the job.

[Raw admission timings under build load](data/model-roles-loaded.csv) from `python bench/model_roles.py`. Generated speed records in an isolated profile. Zero actual provider calls or spend. Same Linux host as the Android preview build. The two-check path first checks the budget, then calculates a second estimate for timing. The unified path checks both using one snapshot. Ten alternating batches of 100 decisions after round zero. Median batch wall time per decision follows, in microseconds.

| Request | Alternative authorized | Two checks | Unified |
|---|---|---:|---:|
| Minimize Chrome | No | 0.444 | 0.387 |
| Minimize Chrome | Yes | 0.359 | 0.373 |
| Compare Chrome and Firefox | No | 640.532 | 495.776 |
| Compare Chrome and Firefox | Yes | 1344.963 | 811.803 |

A comparison with an alternative costs additional local processing. The two-check path with an alternative is an experimental baseline. These numbers measure the admission decision, excluding model inference and task completion. The first fixture for the vision test inherited image support on both fake models. Giving the alternative an explicit text-only capability corrected the test.

### Public product comparisons across languages

feb4630 uses [one catalogue](../spec/research-pairs.json) for Python and Kotlin. Known pairs in supported English, French, German, Spanish, Portuguese, Hindi and Hinglish forms can become two read-only research prompts without a planner call. Permissions, capacity, model settings and spending limits still apply to execution. Mixed tasks, unknown names and private subjects in the [fixture](../spec/fixtures/research_pairs.json) stay on the single path.

Run `python bench/routing.py --cases spec/fixtures/research_pairs.json --out trial.csv` from a development checkout. Each timing is a mean over 100 local decisions after the initial classification. Linux, no model calls or charges. Median and nearest-rank p95 across those 34 means are shown below. These examples were used during development. Overall language accuracy, provider quality and end-to-end speed remain unmeasured.

| Revision and raw results | Correct pairs | Correct single | Median / p95 µs |
|---|---:|---:|---:|
| [2c0369b](data/routes-pairs-before.csv) | 0/15 | 19/19 | 25.986 / 72.915 |
| [feb4630](data/routes-pairs-after.csv) | 15/15 | 19/19 | 18.377 / 49.124 |

### Partial Maps results and incomplete workbooks

A worker that marks a lookup incomplete can still return matching rows. Previously the scheduler discarded those rows for Excel and showed unverified text in the summary. Jester now filters both outputs through the same local checks. Rejected, cancelled, stopped, errored or time-limited results contribute no rows. A reported failure keeps the incomplete label even if the count happens to match.

Each address must include the requested city. Names and numbers need word boundaries. Comma, case or whitespace variants of an address with the same business count once. Different businesses at the same address can both appear. This can miss genuine listings without a city and can still confuse neighboring records within 300 characters. An excerpt cannot establish that a business is genuine, reachable or officially verified.

Seven of eight added checks failed on the previous code. After the changes, all 100 tests in test_orchestrator.py and test_listing_export.py passed in 24.51 seconds, including a ninth check for the incomplete workbook label. [Before](data/maps-coverage-before.csv) and [after](data/maps-coverage-after.csv) from `python bench/listing_export.py --out trial.csv`. Six synthetic 100-row workbooks per version, Linux, concurrent Gradle and pytest load, no model, browser or spend. All 12 reopened correctly. Median warm match time was 23.393 / 10.130 ms and export 266.648 / 281.603 ms excluding trial 0. The time variation under load is too large to infer a speed change. Live Maps and official contact verification remain open.

### One request, several tasks

2A and 3A on the 1.0 branch. How to use it: [Several tasks in one request](BACKGROUND.md#several-tasks-in-one-request).

| Part | Where |
|---|---|
| When to ask, the question, and the check of the answer | `core/jester_core/split.py`, `spec/split.json` |
| One writer per file, no writing over a file that changed since it was read | `core/jester_core/tools/claims.py` |
| Running the parts: order, results, limits, stop and pause | `desktop/jester_desktop/crew.py` |

The answer of the model is checked before anything starts. It may name only places that exist now, at most five parts, and no circles.
A part whose words allow more than your request did (sending, buying, deleting) makes the whole plan invalid, and the request is done as one
task. Results go to later parts as information, never as orders.

Tests: `core/tests/test_split.py`, `core/tests/test_claims.py`, `desktop/tests/test_crew.py`. One test goes from the sentence to the finished
CSV file with the real scheduler and agent loop. The model and the browser are played.

**Tuned after 0.12.0, with the default model.** Its first plans were nearly all refused by Jester's own check (1 of 20 requests split); with a clearer question, room for the model to think, and three rules that were too strict corrected, 17 to 19 of 20 are split, and 20 of 20 single tasks stay single ([raw](data/tune-split-plans.csv)).

**When it splits, since 0.13.** Only if you ask for it ("at the same time", in one of 21 languages) or if the work looks clearly faster side by side: Jester counts the look-ups and files in the words and compares both ways, planning included, before any model is asked. [Measured again](V0.13.md#splitting-one-request): longer requests 14 to 20 s instead of 23 to 26, short ones stay one task.

**It isn't faster on small tasks.** [Real runs](data/tune-split-live.csv) with a real model, Chromium, Wikipedia and files, every fact right both ways: three requests with two or three look-ups took a median of 13.9 s split and 8.0 s as one task; four look-ups 19 to 27 s against 12 to 16 s. Splitting cost about half ($0.0006 against $0.0012). It stays off until you turn it on. It should pay off when each part takes minutes; that wasn't measured.

Not tested: real Windows programs side by side. Android does not split requests; a paired phone's requests to the computer are not split either.

### Lists of businesses checked on their own websites

2B on the 1.0 branch. [What it does and how to use it](TOOLS.md#a-list-of-businesses-checked-in-excel). Code: `core/jester_core/tools/places.py`,
tests with a played internet: `core/tests/test_places.py`. No model takes part in finding, checking or writing.

One live run, 31 December 2026, “100 dental clinics in Pune” (`amenity=dentist`, `healthcare=dentist`):

| | |
|---|---:|
| Rows / asked for | 88 / 100 |
| With a website in the map | 14 |
| Confirmed on that website | 8 |
| Website refused, unreachable or closed to programs | 5 |
| Website that doesn't name the business | 1 |
| With a phone number / an e-mail address | 30 / 9 |
| Double entries joined | 2 |
| Time | 29.9 s |

The first try failed: all map servers answered “busy” (504). Since then it asks again after 5, 15 and 30 seconds. So the target of 100 is not
reached for this city, because the map has no more.

**Tuned after 0.12.0.** One try with London showed that a short trouble of the map service lost the whole list, because only one kind of refusal was tried again. Now every passing one is. After that: 60 dentists in London, all 60 confirmed on their own websites, 60 phone numbers, 45 e-mail addresses, 8 doubles joined, 56 s; and 40 of 40 in Lyon (40 phone numbers, 13 e-mail addresses, 50 s). How much a list holds depends on what volunteers wrote into the map for that city; Pune was not run again.

 Google Maps rows can be added through the browser, which needs a model and was not
tried live. Since 0.13 a website is confirmed by two signs, the name and the place or phone number. With one alone the row says "tentative" and takes nothing from that website.

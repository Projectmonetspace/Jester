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

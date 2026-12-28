# Contributing to Jester

Thank you for helping. The most useful things right now are reports from real computers and phones, above all Macs, and fixes to the
translations of button names.

## Report a bug or suggest something

Open an [issue](https://github.com/Projectmonetspace/Jester/issues/new/choose). For a bug, add the output of `jester-cli doctor` (it
never shows keys). For a security problem, follow the [security policy](SECURITY.md) instead.

## Set up the code

You need Python 3.11 or later and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Projectmonetspace/Jester && cd Jester
uv sync --all-packages
uv run pytest                                    # no network, no keys
uv run jester bench --dry-run                    # all 20 benchmark tasks with a scripted model
uv run jester run --dry-run "email Sam about lunch"
```

On Linux, run the tests under a virtual screen so that none are skipped: `xvfb-run -a uv run pytest`. For the Android app:

```bash
cd android && ./gradlew :agent:test              # the agent, any JDK 17 or later
```

## Where things are

| Folder | What |
|---|---|
| `spec/` | the rules both apps share: actions, prompts, risk rules, models and test cases |
| `core/` | the agent in Python: the loop, model providers, safety |
| `desktop/` | screen, mouse, keyboard, voice and the pill |
| `android/` | the Android app in Kotlin |
| `bench/` | the benchmark |

[ARCHITECTURE.md](ARCHITECTURE.md) explains how they fit together.

## Send a change

1. Keep it to one topic, and add a test that fails without your change.
2. If you change a rule in `spec/`, both the Python and the Kotlin tests must pass.
3. Say in the pull request what you tried by hand and on which system. "Not tried on Windows" is a good thing to write.
4. Don't weaken a safety rule to make a task work. If a rule is wrong, open an issue about it.

**Is a button name missing in your language?** They are in [`spec/risk-rules.json`](spec/risk-rules.json) under `labels_translated` and
`task_words_by_language`.

Jester stays small on purpose: ask in an issue before you add a dependency. By contributing you agree that your work is licensed under
[Apache-2.0](LICENSE).

## Reporting performance in releases

Publish measured results and the raw, sanitized per-run timings together. Include failures, the exact
revision, hardware, any simulated components, the number of trials and what the clock includes.
Link the data from the README, release notes and product page. Separate new measurements from earlier
benchmarks and keep credentials, private prompts and personal data out of the files.

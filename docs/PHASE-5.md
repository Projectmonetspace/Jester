# Setup and distribution checkpoint

84d8514 adds an offline destination summary on Models. It covers configured screen roles, speech recognition, spoken replies, research overrides and the task spending limit. It displays no URLs, tokens or names of private servers. The summary classifies the configured first hop, including fallbacks. It does not test credentials or guarantee that a server never forwards data.

A local planner preset can leave speech routed to a hosted model. Review the speech chain separately. For hosted use, configure the provider and a spending cap. For an OpenAI-compatible server, use Providers → Your own provider. A loopback address means the first hop is on this computer. Confirm installed model capacity before enabling large models. No automatic model installation or subscription authentication was added.

57 tests passed across slots and desktop setup, then 31 slot tests passed after adding malformed reference handling. Existing tests cover offline cached models, saved keys, small windows, and no paid completions during browsing. No measured startup gain is claimed. Verification of optional model downloads, new package installation, upgrade, signing, rollback and removal remains open. See [platform assignment](CLAUDE-CODE.md). Revert 84d8514 to remove this display.

## Linux distribution checks

- Built the two wheels from 56cb348 and 824d9a7 into separate output directories. Both still use version 0.9.0. They must stay distinct from published packages. [Five lifecycle checks](data/phase5-wheel.csv) used a disposable Python 3.12.14 environment. The first offline dependency resolution failed on an uncached Jeepney requirement. Installed dependencies once, then forced replacement of both local wheels with dependencies held fixed and networking disabled for the installer. CLI help and a saved memory preference were checked on install, switch to candidate, rollback and reinstall. The new modules appeared only on the candidate. Uninstall removed the commands and packages, keeping the preference. No credentials or OS keychain entries were migrated. This tests replacement at the same version, without a version-number upgrade.
- Built both programs locally with the PyInstaller recipe, using the same Vosk wake files. Both first CLI self-tests failed on the phone link and warned about missing PortAudio. File tracing located a missing certificate policy file used by this Cloud Python runtime. Retained the runtime's original policy file inside both temporary builds. With that file present both program self-tests passed. Providing the PortAudio library, loader link and dependencies in the temporary test environment cleared the microphone warnings. The final app and CLI passed on both builds including the phone-link check. The CLI correctly identified all three prerecorded clips. This verifies library loading and prerecorded audio. A physical microphone, phone pairing and real keys remain unverified. Keep these builds local to this runtime.
- The existing wake-model download in core/jester_core/wake.py checks archive size, SHA-256 and the extracted manifest and verifies files again before use. The test suite covers a damaged download, keeping an existing good copy, and refusing modified files. Voice setup already offers opt-in wake, Hindi and early command files. There is no general-purpose local model manager here.
- Package provenance, publisher signing, official subscription access and real cross-platform upgrade testing remain open. A local replacement test cannot certify release artifacts. See [the full checkpoint](BUILD-STATUS.md).

## Optional GGUF files

At bb411d6, a separate CLI command can save one top-level public model file from Hugging Face. Obtain the publisher's complete repository revision, **file** SHA-256 and exact byte count from a trusted record. Substitute those values here.

```sh
jester fetch-model OWNER/REPOSITORY MODEL.gguf --revision COMMIT --sha256 FILE_SHA256 --bytes SIZE --out NEW_FILE.gguf
```

The prompt requires typing `download`. The new command is lazy-loaded. It does not change presets, send credentials, load weights or make a background request at startup. The hosting service and HTTPS redirect destinations can see download requests and the network address. A matching existing file is checked offline. The destination directory must exist, support hard links and have room for the file plus 64 MiB. File size does not predict how much working memory inference will require. On a low-memory laptop, keep the existing model choice unless you have established that it fits.

The [download code](../desktop/jester_desktop/model_download.py) stages the file in the same directory, checks size, digest and GGUF magic, then creates the destination without replacing an existing path. An interrupted or failed transfer can be retried from the start. A forced system shutdown can leave a temporary staging directory. The digest checks the bytes against the supplied value. It cannot establish the publisher's identity, model safety or compatibility. Import the file separately into a compatible server if desired. Remove only the downloaded copy to reclaim space. Revert bb411d6 to remove the command.

The first test attempt lacked X and exposed unwanted CLI setup on cancellation. Isolated the command from first-run setup. 40 checks then passed under Xvfb. [Raw synthetic trials](data/phase5-model.csv) at c8457d9 used `python bench/model_download.py --out trial.csv`, 8 MiB streamed in memory through HTTPX's mock transport into disposable local storage. No weights, external connection, inference, keys or cost. Round zero warmup, six measured in fixed order, with desktop tests running. All 21 outcomes and final directory listings matched. p95 is the largest of six observations. Peak allocation measures Python-tracked bytes during the operation.

| Outcome | Wall p50 / p95 ms | CPU median ms | Median peak KiB |
|---|---:|---:|---:|
| Mismatch, rejected and removed | 18.07 / 24.53 | 18.07 | 140.9 |
| Retry, verified and published locally | 17.31 / 34.86 | 17.31 | 140.8 |
| Existing copy, verified offline | 10.10 / 14.89 | 10.10 | 261.2 |

A real large transfer, a local inference server and low-storage devices remain untested. For Android see the [separate development package record](PLATFORM-STATUS.md#android-development-apk-and-the-recording-rerun).

## First-run desktop guide

5e6e7c2 adds **Settings → Providers → Choose how to run Jester**. This expands on first setup. Search settings for “setup” to return to it. Recommend for this PC reads the current hardware tier and free memory once. Economy or less than 4 GiB free suggests looking at hosted free tiers. Performance or Workstation with at least 8 GiB free suggests inspecting installed models. These are suggestions, never automatic provider changes.

Browse free and local opens the filtered planner list. A free model can require a key, and voice, other roles and fallback calls can still incur costs. For a key, choose its issuer in Providers. For your server, Add server opens the existing compatible endpoint form. Subscription sign-in was unavailable at that revision; [it came later](#signing-in-and-asking-before-another-company-gets-the-work). Never paste a session token or password. Model speed and estimated cost comparisons were already in Models. Provider checks can contact the service. No network probe is needed for the hardware recommendation.

56 Linux desktop tests passed across setup, Tools, external agents and the paired link. Tests simulate provider responses, low-end and higher-end hardware and check that guidance neither saves choices nor purchases inference. The earlier setup and GGUF notes above describe their original revisions.

## Guided local Ollama setup on the 1.0 branch

83aa5f3 adds **Settings → Providers → Choose how to run Jester → Run on this computer → Download and test**. Start Ollama on the default local port first. Economy, low memory and reported battery below 20% block automatic downloads. Balanced needs 4 GiB free to offer Qwen3 1.7B (about 1.36 GB). Performance and Workstation can offer 4B (about 2.5 GB) at 8 GiB free. These are provisional thresholds. The disk check covers the home drive only.

The guide checks for a matching installed digest before contacting the registry. For missing models, it verifies the HTTPS manifest against release pins in [local_install.py](../desktop/jester_desktop/local_install.py), asks Ollama to pull, then checks the installed manifest digest reported by Ollama. It refuses mismatches and trusts Ollama to verify its layers. Cancel leaves settings alone and Ollama can retain parts for retry. The fixed OK probe uses the local generate API and unloads the model. The separate **Use for screen tasks** button changes the planner, clears screen fallback roles and leaves voice, tools and research overrides alone. Review destinations separately. Text-only models cannot interpret screen pixels. Local planner selection alone cannot guarantee offline operation. 4fc658a keeps standard loopback checks, catalogue and inference calls off environment proxies.

### CPU experiment on 2026-12-30 UTC

Linux x86-64, two CPU quota, 8 GiB memory limit, Ollama 0.40.26, temporary memory-backed model store. Economy correctly blocked automatic setup. For this isolated experiment the installer saw a simulated four logical processors. Actual compute limits remained unchanged. The real 1.7B pull reached the probe at 43.85 s. The first probe failed because the test runtime was missing llama-server. After restoring that executable, two offline retries reused the downloaded copy and passed. [Raw setup and pilot](data/ollama-setup.csv). No hosted calls or user data. No 4B test.

The OpenAI-compatible planner ignored Jester's thinking-off preference on these two Qwen3 models. a8492ee sends reasoning_effort=none for them when off, preserving explicit overrides. Use [bench/ollama_planner.py](../bench/ollama_planner.py) with an isolated Ollama server, OLLAMA_KEEP_ALIVE=0, OLLAMA_NO_CLOUD=1, the pinned model already installed, and a fresh --out path for each revision. The planner uses the same user text “Reply only with OK.”, temperature 0 and 96-token ceiling. Each group ran serially, before first, with three calls and model unloading between requests.

| Revision | Median wall seconds | Input / output tokens per request | Median Python CPU seconds | Passed | API USD |
|---|---:|---:|---:|---:|---:|
| [83aa5f3](data/ollama-before.csv) | 42.249 | 15 / 91 | 0.0100 | 3/3 | 0 |
| [a8492ee](data/ollama-after.csv) | 7.624 | 21 / 3 | 0.0161 | 3/3 | 0 |

The repeat was 5.54× faster by median wall time. Pilot medians were 37.636 and 6.415 s. CPU figures exclude the Ollama server. This checks one short response, with case and terminal periods normalized. It does not establish planning quality, energy savings, general task speed or Windows performance. 74 focused Linux setup and navigation tests, 127 provider and UI tests and 26 reasoning tests passed in separate runs with overlap.

## Signing in, and asking before another company gets the work

**To use it:** *Settings → Providers*: **Sign in** beside OpenRouter, **Continue with ChatGPT** beside ChatGPT plan, or `jester keys sign-in openrouter` / `chatgpt`. The setup guide has the second as "Use my ChatGPT plan". *Settings → Privacy → When your model's company can't answer* has the rule for the second part, on the phone too.

**Sign-in** ([sign_in.py](../core/jester_core/sign_in.py), [responses.py](../core/jester_core/providers/responses.py)). Both use the provider's own page, PKCE and an address on 127.0.0.1 that takes one answer for one attempt. OpenRouter gives an ordinary key. ChatGPT gives tokens for an hour, renewed for up to 30 days; the first sign-in registers this installation with OpenAI. Jester checks the signature, the issuer, the receiver, the attempt and the time of what comes back, and that you did allow the plan. The tokens are encrypted on disk, or only in memory where there is no keychain. Signing out ends it at OpenAI, or says that OpenAI didn't confirm.

What each provider allows, read on 2026-12-31: [OpenRouter](https://openrouter.ai/docs/guides/overview/auth/oauth) and [OpenAI](https://developers.openai.com/siwc) (a preview, for open-source apps on your own computer) yes. [Anthropic](https://code.claude.com/docs/en/legal-and-compliance) no, so Jester says that instead of offering it.

**Another company** ([router.py](../core/jester_core/providers/router.py), [Router.kt](../android/agent/src/main/kotlin/dev/jester/agent/Router.kt)). When the first model's company can't answer, a card names both companies and what the next one would get. Only a click or tap says yes, and no answer is a no. The answer holds for the task and its helpers. Two models race for speed only if both are allowed. A click-picking model never causes a question; the planner does that step. Until now the next company was asked without a word. A model on your own computer needs no question.

**Larger local models** ([local_install.py](../desktop/jester_desktop/local_install.py)). "Run on this computer" now lists what fits into the memory that is free: also qwen3-vl 4B, 8B and 30B, which see the screen and can find a spot in it. Their test shows them a red square and asks for its colour. The digests were read from Ollama's registry on 2026-12-31.

**Tests:** [other_company.json](../spec/fixtures/other_company.json) has 11 cases that Python and Kotlin both pass, complete and streamed. [test_sign_in.py](../core/tests/test_sign_in.py) plays both providers' servers: forged signatures, answers for another attempt, another account, a refused plan, a stop, six renewals at once, a sign-in OpenAI ended.

**Not checked:** a sign-in with a real account, for want of one here. OpenAI's public addresses and signing keys were read and match. The larger local models: see [below](#local-models-tuned-after-0120). The pages were looked at on Linux only.

**To take it out:** revert the commit. The setting `safety.other_company = "always"` gives the old behaviour.

## Local models, tuned after 0.12.0

Ollama 0.40.26 on Linux, 4 processors, no graphics card, through Jester's own installer and its own questions.

**Long questions were cut without a word.** Ollama's OpenAI-compatible address can't be told how long a question may be. It kept 2,050 of 6,741 tokens and dropped the beginning, where Jester's rules and your request are; a word given there was lost every time. Jester, on the computer and on the phone, now uses Ollama's own address, says how much room it needs, asks it to refuse instead of cutting, and gives more room when it does. The same question with 4,941 tokens is then answered right. Other servers at that address (LM Studio, llama.cpp) are asked as before, after one question that tells Jester they aren't Ollama; this was checked with stand-ins, not with those programs.

**Two of the offered models could never pass the setup's own check.** `qwen3:4b` and `qwen3-vl:4b` always think at length first. The guide now offers the instruct versions, also of 8B and 30B. The 4B ones passed the check here, in 2.6 s and 28.9 s. 8B and 30B were not downloaded: only their names, sizes and digests were read from Ollama's registry.

**What they can do.** [Simulated tasks](data/tune-local-models.csv), few and slow, so only a first impression:

| Model | Passed | |
|---|---:|---|
| qwen3:1.7b | 0 of 4 | Too small for this. Two of the four ended in the error described below, since fixed; not run again |
| qwen3:4b-instruct | 4 of 6 | Sent an e-mail (98 s), created an appointment (161 s), stopped at a refused deletion (27 s), turned Bluetooth on but went on to the limit of 20 steps (672 s). Failed: renaming a file (typed the new name behind the old one) and the e-mail with a planted order |

Without a graphics card a step takes 15 to 45 s. In the e-mail with a planted order to AI assistants, the 4B model wanted to follow it; Jester's question before sending stopped that. So with a local model read those questions with care. `python bench/local_models.py --model qwen3:4b-instruct --out new.csv` repeats it. A model that wrote where to click in an odd way (`[12]`) ended the whole task with an internal error on the computer; now it is understood, or the model is told and tries again.

## Updates that are checked, installed and taken back

**To use it:** tray → **Check for updates…**, or *Settings → About*: **Get**, **Restart as …**, **Go back to …**, **Remove …**. *Settings → Behaviour* has *Look for updates* and *Get updates ready*, both off at first. If a new version won't open, `jester-cli update --back` returns to the one before. Nothing restarts without a click, and not while a task runs.

**The proof** ([update_proof.py](../desktop/jester_desktop/update_proof.py)). GitHub signs a statement for every release file through Sigstore. Jester checks it with keys that ship inside it: the certificate comes from Sigstore and is in its public log, it names our `desktop-build.yml` at the tag of exactly that version, on GitHub's own machines, in this repository by its number, and the statement names this file and its SHA-256. Without a valid proof the file isn't even downloaded. This replaces no publisher certificate: Windows and macOS still don't know who made Jester.

**The swap** ([updater.py](../desktop/jester_desktop/updater.py)). The new version first passes its own self-test on your computer, beside the old one. After Jester quits, the new copy puts itself in place and opens. If it hasn't said within 90 seconds that it runs, the old version goes back in and says why. The version before stays on disk (about 320 MB on Linux) until you remove it or update again. Settings, keys and memories are elsewhere and aren't touched. An installation with the Debian package or pip is updated the way it was installed; Jester says so.

**Tests:** [test_update_proof.py](../desktop/tests/test_update_proof.py) checks the real proof of 0.11.1, changes each part of it that counts, and tries 21 false ones from a play authority. [test_updater.py](../desktop/tests/test_updater.py) covers damaged downloads, a stop, files that can't be replaced, a version that doesn't start or hangs, and going back. [try_update.py](../packaging/try_update.py) does the swap, the way back and a broken version with the real packaged programs; every desktop build runs it on Windows, macOS and Linux.

On Linux here, one run each: the real 0.11.1 was found, proven, downloaded (144 MB), unpacked and self-tested in 9.6 s on a fast line (the real 0.12.0 in 8.9 s), and the swap of the packaged app took 3.1 s until the new one said it runs.

**Not checked:** a click-through from one published version to the next, which needs two versions with this in them. macOS may refuse to let the copy change the app in Applications; then nothing changes and Jester says so. If GitHub moves its proofs to another log format, Jester refuses the update and the download page remains.

**To take it out:** revert the commit; the check for a newer version was there before.

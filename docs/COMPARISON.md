# OpenAI Skydive alternatives compared: Jester, Opensky, Freefall, DeskDive and more

Choose Jester if you want one free assistant for your computer and your Android phone, with any AI model. Choose Skydive if speed
matters most and you already pay for ChatGPT Pro. Other open-source tools are the better choice for some needs, listed below.

We make Jester. What we say about the others comes from their own pages and READMEs, read on 24 December 2026. These projects change
every week, so check before you decide.

## Jester and OpenAI Skydive

See the [table in the README](../README.md#is-jester-an-alternative-to-openai-skydive) or the
[full comparison on our website](https://projectmonet.org/jester/openai-skydive-alternative/).

## Jester and the open-source alternatives

| Tool | Runs on | AI models | Licence | Its strongest point |
|---|---|---|---|---|
| **Jester** | Windows, Linux (X11), Android; macOS from source | any hosted, local or OpenAI-compatible model | Apache-2.0 | your computer and your phone, connected; approvals recognised in seven languages; Hindi and Hinglish |
| [Opensky](https://github.com/saadkamal/opensky) | macOS, Windows, Linux | ChatGPT sign-in, API keys, local models | MIT | signed downloads for Mac and Windows |
| [Freefall](https://github.com/walidboulanouar/freefall) | macOS 14+ on Apple silicon; Windows and Linux in preview | any hosted or local model | MIT | starts acting while you are still talking |
| [DeskDive](https://github.com/lymvista/DeskDive) | Linux (X11 and Wayland), macOS, Windows | any model | MIT or Apache-2.0 | one small program of about 10 to 14 MB; works on Wayland |
| [localdive](https://github.com/EschatiaLabs/localdive) | macOS, Windows, Linux (X11) | local models first | Apache-2.0 | runs on your own machine from the start, speech included |
| [MiniSkydive](https://github.com/MiG-NJU/MiniSkydive) | macOS; Windows, Linux and Android in preview | OpenAI-compatible, OpenAI Realtime, Gemini Live | Apache-2.0 | published scores on OSWorld-Verified |
| [Agent S](https://github.com/simular-ai/Agent-S) | macOS 14+ on Apple silicon, Windows | hosted, or local through Ollama | Apache-2.0 | research results: 72.6% on OSWorld; a sandbox on your Mac |
| [OpenPhoneUse](https://github.com/joungminsung/OpenPhoneUse) | Android 11+ | ChatGPT sign-in, OpenAI, Claude, Gemini, Grok and others | MIT | made only for the phone, with its own test results |

## Where Jester is strong

- **Computer and phone together.** Jester has a desktop app and an app of its own for Android. Connect them, and each can give the
  other tasks, send files and share what you asked it to remember, straight over your own network ([how](DEVICES.md)).
- **The approval rules don't depend on the model.** Fixed rules decide what needs your click, in English, Hindi, Spanish, French,
  German, Portuguese and Arabic. A model can add an approval but never remove one.
- **Your words set the limits.** If you never asked to send, call, delete or buy, Jester refuses it, whatever a page or a model says.
- **It is cheap by design.** It reads the list of buttons from the system and sends a screenshot only when needed. Our test tasks cost
  $0.0001 to $0.0013 each ([results](RESULTS.md)). Every call is checked against your limits before it is sent.
- **You can check it.** The code, the benchmark, the raw results and the failures are all in this repository, and release files carry
  [a signed proof of where they were built](SETUP.md#check-a-download).

## Where another tool is better

- **You want the fastest one:** Skydive watches live video. Freefall and MiniSkydive start while you are still talking.
- **You want a signed Mac app:** Opensky. Jester's newest Mac file is from 0.6.1, is not signed, and hasn't been tried on a real Mac.
- **You use Wayland:** DeskDive.
- **You want published benchmark scores:** Agent S and MiniSkydive. Jester has only [its own small tests](RESULTS.md).

## Related

- [Common questions](FAQ.md)
- [AI models for Jester](MODELS.md)
- [Our research on these projects](../RESEARCH.md), from before Jester was built

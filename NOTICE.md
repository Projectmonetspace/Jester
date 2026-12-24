# NOTICE

Jester
Copyright 2026 The Jester authors.
Licensed under the Apache License, Version 2.0 (see LICENSE).

## Third-party code and ideas

Jester contains no code copied from GPL or AGPL projects. Ideas from such projects were reimplemented
from scratch. Code or constants reused from permissively licensed projects are listed here with their
original notices.

### UI-TARS (Apache-2.0)

`core/jester_core/grounding/coords.py` (`smart_resize`) reimplements the image-resize rule that UI-TARS-1.5
and Qwen2.5-VL use to map coordinates. It uses the same constants: factor 28, minimum 100·28² pixels,
maximum 16384·28² pixels, maximum aspect ratio 200. These come from the UI-TARS repository
(README_coordinates.md):

    UI-TARS, by ByteDance Seed. Licensed under the Apache License, Version 2.0.
    https://github.com/bytedance/UI-TARS

The UI-TARS and AutoGLM action grammars that Jester parses (`grounding/parse.py`,
`spec/prompts/uitars_actions_*.md`) are written from those projects' public documentation
(UI-TARS: Apache-2.0; Open-AutoGLM: Apache-2.0). No source files were copied.

### Ideas only (no code copied)

These projects shaped the design; Jester's code for these ideas is original:

| Project | Licence | Idea |
|---|---|---|
| Freefall | MIT | Fake/dry-run provider; per-step streaming of actions; acting on a spoken request as soon as it is complete |
| OpenSkydive (ReallyFloppyPenguin) | MIT | Always-on microphone cut into sentences by loudness and a short pause; an optional wake word with a few seconds of follow-up without it |
| opensky | MIT | Local fast path for trivial commands; "show numbers / click N" |
| Jiwa (Aryabandhu, Yashu Developer; fork of opensky) | MIT | A tap whose target is known only from the screenshot gets the same safety check as a labelled one; Hindi and Hinglish fast-path commands with Devanagari app names; zooming in on a crop to refine a grounding point; ignoring transcripts that look invented (repeated phrases, more words than the audio can hold) and a higher bar before sound counts as speech |
| DeskDive | Apache-2.0 | Takeover deadband; releasing held inputs on stop; physical-only approval |
| Valen open-skydive | Apache-2.0 | Optional second-opinion coordinate check |
| OmniParser | CC-BY-4.0 (code), MIT (v3 weights) | Set-of-marks prompting (not bundled) |
| mobilerun / droidrun portal | AGPL-3.0 | Accessibility-tree observation on Android: reimplemented from scratch, no code used |

### Runtime dependencies

These are installed separately and are not included in this repository:

| Package | Licence |
|---|---|
| httpx | BSD-3-Clause |
| Pillow | MIT-CMU (HPND) |
| fastjsonschema | BSD-3-Clause |
| keyring (optional) | MIT |
| faster-whisper (optional, `voice` extra) | MIT; bundles the Silero VAD model (MIT) |
| pytest, jsonschema (development only) | MIT |
| PySide6-Essentials / Qt 6 (desktop HUD) | LGPL-3.0; used unmodified as dynamically linked libraries, replaceable by the user |
| mss (desktop capture and HUD backdrop) | MIT |
| pynput (desktop input, listeners and hotkeys) | LGPL-3.0; used unmodified, replaceable by the user |
| python-xlib (pulled in by pynput on Linux) | LGPL-2.1+; used unmodified |
| jeepney (AT-SPI over D-Bus, Linux) | MIT |
| cryptography (makes this computer's certificate for the link to your phone) | Apache-2.0 or BSD-3-Clause |
| comtypes (UI Automation, Windows) | MIT |
| pyobjc (AX, NSWorkspace, macOS; pulled in by pynput) | MIT |
| sounddevice (push-to-talk, `voice` extra) | MIT; uses PortAudio (MIT-style) |

External programs that ADB mode runs if you install them (not bundled, no code copied):

| Program | Licence |
|---|---|
| adb (Android SDK platform-tools) | Apache-2.0 source (AOSP); Google's binaries come under the Android SDK licence |
| scrcpy (optional `--view` mirror) | Apache-2.0 |
| numpy (`voice` extra) | BSD-3-Clause |

#### Android app (bundled into the APK, minified by R8)

| Package | Licence |
|---|---|
| Kotlin standard library; kotlinx-coroutines (pulled in by Compose and lifecycle) | Apache-2.0 |
| OkHttp, Okio (Square) | Apache-2.0 |
| AndroidX: core, activity, lifecycle, savedstate, Compose (UI, foundation, Material 3) | Apache-2.0 |
| AndroidX security-crypto, with Google Tink | Apache-2.0 |
| MockWebServer (tests only, not in the APK) | Apache-2.0 |
| JUnit 5 (tests only, not in the APK) | EPL-2.0 |

The HUD's look (orb, juggling-ball
mark, pill, panel, ghost cursor) is Jester's own and is drawn in code; no third-party artwork or fonts are bundled.

### Models

Jester calls models over their public APIs or a local Ollama server; no model weights are included.
Qwen4-35B-A3B is Apache-2.0 (Qwen team, Alibaba). Qwen-UI-Agent (Tongyi-MAI, Apache-2.0) is listed in the
catalogue's watch list only; it has no public weights yet.

### Pictures

`docs/images/` holds screenshots and a recording of real Jester runs. Those that show Wikipedia pages contain text from Wikipedia
([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)) and photos from Wikimedia Commons, under the licences on the pages
[Eiffel Tower](https://en.wikipedia.org/wiki/Eiffel_Tower) and [Mumbai](https://en.wikipedia.org/wiki/Mumbai). "Harbour Physio" is a
made-up business.

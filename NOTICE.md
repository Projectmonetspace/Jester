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
| Vosk 0.3.45 (macOS: 0.3.44), the on-device wake word for hands-free (`handsfree` extra, and in the desktop downloads) | Apache-2.0, Alpha Cephei Inc.; its library contains Kaldi and OpenFst (Apache-2.0) and OpenBLAS (BSD-3-Clause) |
| vosk-android 0.3.75, the same engine for the phone; not in the app, only downloaded when you choose Jester's own detector | Apache-2.0, Alpha Cephei Inc.; contains Kaldi and OpenFst (Apache-2.0) and OpenBLAS (BSD-3-Clause) |
| LiteRT-LM 0.21.0 and LiteRT 2.5.0, the engine for models on the phone; not in the app, only downloaded when you choose such a model. The app has its own copy of the engine's interface declarations | Apache-2.0, Google LLC |
| JNA 5.18.1 (Android app, to call that engine) | Apache-2.0 or LGPL-2.1-or-later; used under Apache-2.0; contains libffi (MIT) |
| pytest, jsonschema (development only) | MIT |
| PySide6-Essentials / Qt 6 (desktop HUD) | LGPL-3.0; used unmodified as dynamically linked libraries, replaceable by the user |
| mss (desktop capture and HUD backdrop) | MIT |
| pynput (desktop input, listeners and hotkeys) | LGPL-3.0; used unmodified, replaceable by the user |
| python-xlib (pulled in by pynput on Linux) | LGPL-2.1+; used unmodified |
| jeepney (AT-SPI over D-Bus, Linux) | MIT |
| cryptography (makes this computer's certificate for the link to your phone) | Apache-2.0 or BSD-3-Clause |
| comtypes (UI Automation, Windows) | MIT |
| python-docx, python-pptx (Word and PowerPoint files) | MIT |
| openpyxl, et-xmlfile (Excel files) | MIT |
| pypdf (PDF files) | BSD-3-Clause |
| tomlkit (Codex's configuration) | MIT |
| lxml (used by python-docx and python-pptx) | BSD-3-Clause; contains libxml2 and libxslt (MIT) |
| XlsxWriter (pulled in by python-pptx) | BSD-2-Clause |
| pyobjc (AX, NSWorkspace, macOS; pulled in by pynput) | MIT |
| sounddevice (push-to-talk, `voice` extra) | MIT; uses PortAudio (MIT-style) |

External programs that ADB mode runs if you install them (not bundled, no code copied):

| Program | Licence |
|---|---|
| adb (Android SDK platform-tools) | Apache-2.0 source (AOSP); Google's binaries come under the Android SDK licence |
| scrcpy (optional `--view` mirror) | Apache-2.0 |
| numpy (`voice` extra) | BSD-3-Clause |

OpenBLAS, inside Vosk's library: Copyright (c) 2011-2014, The OpenBLAS Project. All rights reserved. Redistribution and use in
source and binary forms, with or without modification, are permitted provided that the following conditions are met:
1. Redistributions of source code must retain the above copyright notice, this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions and the following disclaimer
in the documentation and/or other materials provided with the distribution. 3. Neither the name of the OpenBLAS project nor the
names of its contributors may be used to endorse or promote products derived from this software without specific prior written
permission. THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES,
INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN
NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR
CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS;
OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING
NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

#### Android app (bundled into the APK, minified by R8)

| Package | Licence |
|---|---|
| Kotlin standard library; kotlinx-coroutines (pulled in by Compose and lifecycle) | Apache-2.0 |
| OkHttp, Okio (Square) | Apache-2.0 |
| AndroidX: core, activity, lifecycle, savedstate, Compose (UI, foundation, Material 3) | Apache-2.0 |
| AndroidX security-crypto, with Google Tink | Apache-2.0 |
| MockWebServer (tests only, not in the APK) | Apache-2.0 |
| JUnit 5 (tests only, not in the APK) | EPL-2.0 |

Jester's own look (orb, three juggling balls, pill, panel, ghost cursor) is drawn in code. It also bundles:

| What | Where | Licence |
|---|---|---|
| Manrope, a font by the Manrope Project Authors | app, browser extension, phone app | [OFL-1.1](packaging/fonts/Manrope-OFL.txt) |
| Icons from Lucide, some of them from Feather by Cole Bemis | desktop and phone app | [ISC and MIT](desktop/jester_desktop/assets/icons/LICENSE.txt) |

The Project Monet mark in Setup and About belongs to Project Monet. It is not covered by Jester's Apache licence: it says who
makes Jester, and a changed copy of Jester should leave it out.

### Models

Jester calls models over their public APIs or a local Ollama server. One small model is included in the desktop downloads, or
fetched when you turn on hands-free: `vosk-model-small-en-us-0.15` (Apache-2.0, Copyright 2020 Alpha Cephei Inc.,
https://alphacephei.com/vosk/models), used only to hear the wake word and "stop". Changed by Jester: its general language graph
is left out and its word list is stored as text.
"I also speak Hindi" fetches a second one, `vosk-model-small-hi-0.22` (Apache-2.0, Alpha Cephei Inc., same page), changed the same way.
"Prefer my voice" fetches `vosk-model-spk-0.4` (Apache-2.0, same page; made from the Kaldi recipe callhome_diarization/v2 by David Snyder), unchanged.
"On this phone" fetches a model of your choice from Hugging Face, unchanged: Gemma 4 E2B (Apache-2.0, Google LLC) or Qwen3.5 0.8B (Apache-2.0, Alibaba Cloud), both in the
form the LiteRT community published.
Qwen4-35B-A3B is Apache-2.0 (Qwen team, Alibaba). Qwen-UI-Agent (Tongyi-MAI, Apache-2.0) is listed in the
catalogue's watch list only; it has no public weights yet.

### Pictures

`docs/images/` holds screenshots and a recording of real Jester runs. Those that show Wikipedia pages contain text from Wikipedia
([CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)) and photos from Wikimedia Commons, under the licences on the pages
[Eiffel Tower](https://en.wikipedia.org/wiki/Eiffel_Tower), [Juggling](https://en.wikipedia.org/wiki/Juggling),
[Main Page](https://en.wikipedia.org/wiki/Main_Page) and [Mumbai](https://en.wikipedia.org/wiki/Mumbai). "Harbour Physio" is a
made-up business.

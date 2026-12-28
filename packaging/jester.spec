# PyInstaller recipe for the desktop downloads (built by .github/workflows/desktop-build.yml on each OS).
# Output: dist/Jester/ (Windows, Linux) or dist/Jester.app (macOS), each with two programs:
#   Jester      the app: double-click it (no console window on Windows/macOS)
#   jester-cli  the same `jester` command for a terminal
import importlib.util
import json
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
SPEC = ROOT / "spec"
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "core/jester_core/__init__.py").read_text(encoding="utf-8"))[1]
ICONS = ROOT / "build" / "icons"

# The shared /spec contract, where jester_core looks for it in a wheel (jester_core/_spec). No test fixtures.
datas = [(str(p), str(Path("jester_core/_spec") / p.parent.relative_to(SPEC)))
         for p in SPEC.rglob("*") if p.is_file() and "fixtures" not in p.relative_to(SPEC).parts]

# The browser extension: Jester copies it to its data folder, and Chrome or Edge loads it from there.
datas += [(str(p), "jester_desktop/extension") for p in (ROOT / "desktop" / "jester_desktop" / "extension").iterdir()]

# The font, the icons and the marks (look.py).
ASSETS = ROOT / "desktop" / "jester_desktop" / "assets"
datas += [(str(p), str(Path("jester_desktop/assets") / p.parent.relative_to(ASSETS))) for p in ASSETS.rglob("*") if p.is_file()]

datas += collect_data_files("docx") + collect_data_files("pptx")       # the empty documents new files start from

datas += [(str(ROOT / "LICENSE"), "."), (str(ROOT / "NOTICE.md"), ".")]      # the licences of what is inside

# The on-device wake word: Vosk's library (only the library: jester_core.wake calls it directly) and its slimmed model.
vosk = Path(importlib.util.find_spec("vosk").submodule_search_locations[0])
binaries = [(str(p), "vosk") for p in vosk.iterdir() if p.suffix in (".dll", ".so", ".dyld")]
MODEL = ROOT / "build" / "wake-model"
if not (MODEL / "graph" / "Gr.fst").is_file():
    raise SystemExit("No wake word files: run  python packaging/fetch_wake_model.py build/wake-model  first.")
FOLDER = "wake-model" if (MODEL / "graph" / "words.txt").is_file() else "wake-model-early"       # fetched with --early
datas += [(str(p), str(Path(FOLDER) / p.parent.relative_to(MODEL))) for p in MODEL.rglob("*") if p.is_file()]

hidden = collect_submodules("jester_core") + collect_submodules("jester_desktop") + collect_submodules("keyring.backends")
hidden += ["sounddevice", "_cffi_backend", "docx", "openpyxl", "pptx", "pypdf", "lxml._elementpath"]  # the microphone (PortAudio ships inside on Windows and macOS)
if sys.platform == "win32":
    hidden += ["pynput.keyboard._win32", "pynput.mouse._win32", "comtypes.stream"]
elif sys.platform == "darwin":
    hidden += ["pynput.keyboard._darwin", "pynput.mouse._darwin"]
else:
    hidden += ["pynput.keyboard._xorg", "pynput.mouse._xorg", "keyring.backends.SecretService"]

# Save the config compiler's output in the build tree. Never generate code from the user's config.
from jester_core.spec import frozen_config_source

generated = ROOT / "build" / "validators"
generated.mkdir(parents=True, exist_ok=True)
schema = json.loads((SPEC / "schema" / "model-config.schema.json").read_text(encoding="utf-8"))
(generated / "_jester_frozen_config.py").write_text(frozen_config_source(schema), encoding="utf-8")
hidden.append("_jester_frozen_config")

a = Analysis([str(ROOT / "packaging" / "jester_main.py")], pathex=[str(generated)], datas=datas, binaries=binaries, hiddenimports=hidden,
             excludes=["tkinter", "faster_whisper", "numpy", "pytest", "jsonschema", "vosk", "requests", "tqdm", "srt",
                       "websockets"])
pyz = PYZ(a.pure)
icon = str(ICONS / ("jester.ico" if sys.platform == "win32" else "jester.icns")) if sys.platform != "linux" else None

app = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Jester", console=sys.platform == "linux", icon=icon,
          disable_windowed_traceback=False)
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name="jester-cli", console=True, icon=icon)
coll = COLLECT(app, cli, a.binaries, a.datas, name="Jester")

if sys.platform == "darwin":
    BUNDLE(coll, name="Jester.app", icon=icon, bundle_identifier="dev.jester.desktop",
           info_plist={
               "CFBundleName": "Jester", "CFBundleDisplayName": "Jester",
               "CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION,
               "LSMinimumSystemVersion": "12.0", "NSHighResolutionCapable": True,
               "NSMicrophoneUsageDescription": "Jester listens while you hold the talk key, or all the time if you turn on hands-free.",
               "NSLocalNetworkUsageDescription": "Jester connects to your own phone, if you pair one.",
               "NSAppleEventsUsageDescription": "Jester opens apps you ask it to.",
           })

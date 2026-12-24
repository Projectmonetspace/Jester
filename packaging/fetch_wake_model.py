"""Get the on-device wake word files for a build: packaging/fetch_wake_model.py build/wake-model [--early]

Downloads Vosk's small US English model (Apache-2.0), checks it against a fixed SHA-256, and keeps the parts Jester uses.
--early: all of it, so apps can open while you are still speaking without another download. The build grows by about 14 MB."""
import sys
from pathlib import Path

from jester_core import wake

args = [a for a in sys.argv[1:] if a != "--early"]
dest = Path(args[0] if args else "build/wake-model").resolve()
wake.fetch_model(dest=dest, lang="early" if "--early" in sys.argv else "en")
print(dest, sum(f.stat().st_size for f in dest.rglob("*") if f.is_file()) // 1_000_000, "MB")

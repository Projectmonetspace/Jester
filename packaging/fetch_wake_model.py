"""Get the on-device wake word files for a build: packaging/fetch_wake_model.py build/wake-model

Downloads Vosk's small US English model (Apache-2.0), checks it against a fixed SHA-256, and keeps the parts Jester uses."""
import sys
from pathlib import Path

from jester_core import wake

dest = Path(sys.argv[1] if len(sys.argv) > 1 else "build/wake-model").resolve()
wake.fetch_model(dest=dest)
print(dest, sum(f.stat().st_size for f in dest.rglob("*") if f.is_file()) // 1_000_000, "MB")

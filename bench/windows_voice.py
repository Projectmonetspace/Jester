"""Offline Windows shortcut regression check. Requires espeak-ng, ffmpeg and Jester's local Vosk wake files.

Run with the desktop environment's Python on any platform. No microphone, app actions or API keys.
Use --out trials.csv to save per-clip times and outcomes without audio or transcripts.
A missed shortcut may use ordinary transcription. A wrong shortcut is a failure.
"""
from __future__ import annotations

import argparse
import csv
import statistics
import subprocess
import time
from pathlib import Path

from jester_core.wake import LocalEars
from jester_desktop.window_commands import SPOKEN

COMMANDS = ("minimize chrome", "minimize file explorer", "minimize chat g p t")
OTHER = (
    "maximize chat g p t", "do not minimize chat g p t", "minimize chat g p t and open chrome",
    "minimize chat", "minimize chat g p t no wait", "stop swarm", "stop task two",
    "maximize chrome", "do not minimize file explorer", "never minimize chrome", "minimize chrome and open firefox",
    "minimize file explorer then open chrome", "can you tell me how to minimize chrome", "minimize chrome no wait",
    "minimize chrome instead of firefox", "don't minimize chrome", "minimize chrome cancel", "open chrome",
    "minimize files", "summarize chrome", "minimize firefox and chrome", "do not minimize chrome",
    "don't minimize file explorer", "please don't minimize chrome", "please do not minimize file explorer",
    "never minimize file explorer", "not minimize chrome", "why minimize chrome", "minimize chrome and",
    "minimize chrome or firefox", "minimize chrome wait", "minimize chrome no", "minimize chrome later",
    "summarize file explorer", "maximize file explorer", "stop minimize chrome", "minimize chrome and file explorer",
)


def sound(voice: str, speed: int, text: str) -> bytes:
    wav = subprocess.check_output(["espeak-ng", "-v", voice, "-s", str(speed), "--stdout", "Jester, " + text])
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", "-", "-ar", "16000", "-ac", "1", "-f", "s16le", "-"], input=wav)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    ears = LocalEars(shortcuts=SPOKEN)
    hits = wrong = total = 0
    times, rows = [], []
    try:
        for voice in ("en-us", "en-gb"):
            for speed in (152, 190):
                for clip, text in enumerate((*COMMANDS, *OTHER), start=1):
                    pcm = sound(voice, speed, text)
                    start = time.perf_counter()
                    got = ears.hear(pcm).shortcut
                    times.append((time.perf_counter() - start) * 1000)
                    outcome = "miss" if text in COMMANDS else "fallback"
                    if text in COMMANDS:
                        total += 1
                    if got:
                        if text in COMMANDS and got == "jester " + text:
                            outcome = "hit"
                            hits += 1
                        else:
                            outcome = "wrong"
                            wrong += 1
                            print("Wrong shortcut", voice, speed, text, "→", got)
                    rows.append((voice, speed, clip, text in COMMANDS, outcome, round(times[-1], 3)))
                print(voice, speed, "finished", flush=True)
    finally:
        ears.close()
        if args.out:
            with args.out.open("x", encoding="utf-8", newline="") as f:
                writer = csv.writer(f, lineterminator="\n")
                writer.writerow(("voice", "words_per_min", "clip", "eligible", "outcome", "decode_ms"))
                writer.writerows(rows)
    print(f"{hits}/{total} commands local, {wrong} wrong shortcuts in {len(times)} clips, "
          f"median final decode {statistics.median(times):.0f} ms")
    if wrong or not hits:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

"""Inspect the US English Chrome shortcut miss using synthetic speech only. No audio or words in CSV."""
from __future__ import annotations

import argparse
import csv
import subprocess
import time
from pathlib import Path

from windows_voice import COMMANDS, SPOKEN, LocalEars, sound


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    samples = (COMMANDS[0], "do not minimize chrome", "minimize chrome no wait", "minimize chrome and open firefox")
    ears = LocalEars(shortcuts=SPOKEN)
    original = ears.engine.confident_words
    seen = {}

    def record(rec, pcm):
        words, confident = original(rec, pcm)
        seen["confident"] = confident
        seen["exact"] = " ".join(word for word, _ in words) == "jester " + COMMANDS[0]
        return words, confident

    ears.engine.confident_words = record
    wrong = 0
    try:
        with args.out.open("x", encoding="utf8", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow("revision speed clip confident exact wake outcome wall_ms cpu_ms".split())
            for speed in (190, 152, 170, 180, 185, 195, 200, 210):
                for index, text in enumerate(samples):
                    pcm = sound("en-us", speed, text)
                    seen.clear()
                    cpu, wall = time.process_time_ns(), time.perf_counter_ns()
                    heard = ears.hear(pcm)
                    wall_ms = (time.perf_counter_ns() - wall) / 1e6
                    cpu_ms = (time.process_time_ns() - cpu) / 1e6
                    result = "miss" if index == 0 else "fallback"
                    if heard.shortcut:
                        result = "hit" if index == 0 and heard.shortcut == "jester " + text else "wrong"
                        wrong += int(result == "wrong")
                    writer.writerow([revision, speed, index, int(seen["confident"]), int(seen["exact"]),
                                     int(heard.kind == "wake"), result, round(wall_ms, 3), round(cpu_ms, 3)])
    finally:
        ears.close()
    if wrong:
        raise SystemExit("Unexpected shortcut. See the output for clip numbers.")


if __name__ == "__main__":
    main()

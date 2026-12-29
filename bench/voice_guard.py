"""Paired offline English stop and shortcut test. No microphone, OS actions or network."""
import argparse
import csv
import subprocess
import time
from pathlib import Path

from windows_voice import COMMANDS, SPOKEN, LocalEars, sound


class OriginalStopGrammar(LocalEars):
    """Reconstruct the older stop vocabulary for the control arm only."""
    def _open(self, engine, phrases, guesses=0):
        if guesses and engine is self.engine:
            phrases = [phrase for phrase in phrases if phrase not in self.shortcuts]
        return super()._open(engine, phrases, guesses)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    samples = [COMMANDS[0], "stop", "stop now", "stop stop", "do not minimize chrome",
               "minimize chrome no wait", "minimize chrome and open firefox", "stop minimize chrome"]
    engines = [OriginalStopGrammar(shortcuts=SPOKEN), LocalEars(shortcuts=SPOKEN)]
    try:
        with args.out.open("x", newline="", encoding="utf8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow("revision voice speed clip variant order kind shortcut wall_ms cpu_ms".split())
            for voice in ["en-us", "en-gb"]:
                for speed in (190, 152, 170, 180, 185, 195, 200, 210):
                    for i, text in enumerate(samples):
                        pcm = sound(voice, speed, text)
                        for order in (0, 1):
                            variant = (i + order + speed + int(voice == "en-gb")) % 2
                            cpu, wall = time.process_time_ns(), time.perf_counter_ns()
                            got = engines[variant].hear(pcm)
                            elapsed, used = time.perf_counter_ns() - wall, time.process_time_ns() - cpu
                            shortcut = "none"
                            if got.shortcut:
                                shortcut = "right" if not i and got.shortcut == "jester " + text else "wrong"
                            w.writerow([revision, voice, speed, i, variant, order + 1, got.kind or "other",
                                        shortcut, round(elapsed / 1e6, 3), round(used / 1e6, 3)])
                        f.flush()
    finally:
        for engine in engines:
            engine.close()


if __name__ == "__main__":
    main()

"""“Prefer my voice” on recordings of people reading: how many of your own sentences are kept and how many of the others' are left out.

python bench/my_voice.py --people LibriSpeech/dev-clean-2 --out new.csv      (needs ffmpeg and the two voice models in Jester's folder)
python bench/my_voice.py --crowd voice_crowd.json --piper libritts_r.onnx vctk.onnx       makes spec/voice_crowd.json (needs piper-tts)

Everybody in turn is the owner: taught with five sentences of 5 s, then judged on ten more of their own and ten of everybody else, cut to
3 s and to 1.6 s. Uses the program's own code. Nothing but counts is written.
"""
from __future__ import annotations

import argparse
import base64
import csv
import json
import random
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from jester_core import my_voice

SAY = "Please find a quiet place for dinner on Friday evening, and tell me about it."


def numbers(job):
    kind, who, path, seconds = job
    global voices
    try:
        voices
    except NameError:
        voices = my_voice.Voices()
    pcm = subprocess.run(["ffmpeg", "-v", "quiet", "-i", path, "-t", str(seconds), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                         capture_output=True, check=True).stdout
    return kind, who, *voices.of(pcm)


def judge(folder: Path, out: str) -> None:
    jobs = []
    for person in sorted(p for p in folder.iterdir() if p.is_dir()):
        files = sorted(map(str, person.rglob("*.flac")))
        random.Random(int(person.name)).shuffle(files)
        jobs += [("teach", person.name, f, 5) for f in files[:5]] + [(s, person.name, f, s) for f in files[5:15] for s in (3, 1.6)]
    with ProcessPoolExecutor(4) as pool:
        got = [g for g in pool.map(numbers, jobs, chunksize=8) if g[2]]
    people = sorted({g[1] for g in got})
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow("seconds owner own own_kept others others_left_out own_kept_fixed_limit others_left_out_fixed_limit".split())
        total = {}
        for me in people:
            taught = [v for kind, who, v, n in got if kind == "teach" and who == me and n >= my_voice.LEARN_FRAMES]
            if len(taught) < 4:
                continue
            mine = my_voice.average(taught)
            for s in (3, 1.6):
                row = [0] * 6
                for kind, who, v, n in got:
                    if kind != s or n < my_voice.JUDGE_FRAMES:
                        continue
                    new, old = my_voice.closer(mine, v) >= my_voice.limit(n), my_voice.alike(mine, v) >= my_voice.ALIKE
                    for i, x in enumerate((1, new, old) if who == me else (0, 0, 0, 1, not new, not old)):
                        row[i] += x
                a = (row[0], row[1], row[3], row[4], row[2], row[5])
                w.writerow([s, people.index(me) + 1, *a])
                total[s] = [x + y for x, y in zip(total.get(s, [0] * 6), a)]
    for s, (own, kept, others, left, kept0, left0) in total.items():
        print(f"{s} s: own kept {kept}/{own} (fixed limit {kept0}), others left out {left / others:.1%} (fixed limit {left0 / others:.1%}) of {others}")


def crowd(out: str, models: list[str]) -> None:
    import numpy as np
    from piper import PiperVoice, SynthesisConfig
    voices, rows = my_voice.Voices(), []
    for n, path in enumerate(models):
        speaks = PiperVoice.load(path)
        for i in random.Random(n + 1).sample(range(speaks.config.num_speakers), 60 if n == 0 else 20):
            a = np.concatenate([c.audio_float_array for c in speaks.synthesize(SAY, SynthesisConfig(speaker_id=i))])
            rate = speaks.config.sample_rate
            at = np.arange(int(len(a) * 16000 / rate)) * rate / 16000
            v, _ = voices.of((np.interp(at, np.arange(len(a)), a) * 32000).clip(-32768, 32767).astype("<i2").tobytes())
            v = np.array(v)
            rows.append(base64.b64encode(np.round(v / np.abs(v).max() * 127).astype("i1").tobytes()).decode())
    note = ("80 voices of the speech programs libritts_r and vctk (Piper), as the numbers of vosk-model-spk-0.4: one signed byte each. "
            "Made by bench/my_voice.py. “Prefer my voice” asks whether a sentence is closer to you than to them.")
    Path(out).write_text(json.dumps({"$comment": note, "size": 128, "voices": rows}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--people", type=Path)
    ap.add_argument("--out", default="new.csv")
    ap.add_argument("--crowd")
    ap.add_argument("--piper", nargs="+", default=[])
    args = ap.parse_args()
    sys.exit(crowd(args.crowd, args.piper) if args.crowd else judge(args.people, args.out))

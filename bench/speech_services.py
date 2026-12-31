"""Which speech-to-text service answers soonest, and how many words does it get wrong? Costs a few cents.

    OPENROUTER_API_KEY=… python bench/speech_services.py --piper DIR --out new.csv [--models a,b]

Made-up sentences in synthetic voices (see orders_voice.py for the voices). --people DIR takes recordings of people instead: DIR/en_us and
DIR/hi_in, each with dev.tsv and the .wav files of huggingface.co/datasets/google/fleurs (CC BY 4.0), the ten shortest of each. The same sound goes through Jester's own code to every
service, on a connection that is already open. Saves numbers only, never sound. It says nothing about your voice, microphone or line.
"""
from __future__ import annotations

import argparse
import csv
import re
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from orders_voice import at_the_microphone, sound

from jester_core import voice
from jester_core.config import load

MODELS = ("google/gemini-2.5-flash-lite,cohere/transcribe-2-nano,cohere/transcribe-2,nvidia/nemotron-3.5-transcribe,moondream/parakeet-ultra,"
          "inworld/inworld-stt-1.5,x-ai/grok-stt-2.0,qwen/qwen-audio-3.1-asr-flash,mistralai/voxtral-mini-transcribe-3-1,elevenlabs/scribe-v3")
TEXTS = ("open chrome and search for the latest news about electric cars", "find three dentists in pune and put them in a table",
         "remind me at five to call the bank", "write an email to sam about lunch on friday", "close the settings window and open my downloads folder")
SHORT = ("volume down", "open spotify", "what time is it", "take a screenshot", "pause the music", "read my last email", "yes, send it", "call mum")
SHORT_VOICES = (("libritts", 88), ("vctk", 31), ("libritts", 310), ("vctk", 95), ("libritts", 612))
VOICES = (("libritts", 200), ("vctk", 12), ("libritts", 733), ("vctk", 77))


def words(text: str) -> list[str]:
    text = re.sub(r"[^\w\s]", "", text.lower().replace("़", ""), flags=re.UNICODE)
    return re.sub(r"\b3\b", "three", re.sub(r"\b5\b", "five", text)).split()


def wrong(said: str, heard: str) -> int:
    a, b = words(said), words(heard)
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (x != y))
    return row[-1]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--piper", default="")
    p.add_argument("--people", default="")
    p.add_argument("--models", default=MODELS)
    p.add_argument("--short", action="store_true", help="short commands after “Jester,”, as hands-free sends them")
    p.add_argument("--rounds", type=int, default=1)
    p.add_argument("--out")
    args = p.parse_args()
    clips = people(Path(args.people)) if args.people else \
        [("en", t, at_the_microphone(sound((e, f"{args.piper}#{s}", 1.0), t), 30, i)) for i, t in enumerate(TEXTS) for e, s in VOICES[i % 2::2]]
    if args.short:
        clips = [("en", "jester " + t, at_the_microphone(sound((e, f"{args.piper}#{s}", 1.0), "Jester, " + t), 30, i))
                 for i, t in enumerate(SHORT) for e, s in SHORT_VOICES]
    cfg = load(None)

    def one(model: str) -> list[dict]:
        t, rows = voice._one(cfg, f"openrouter:{model}"), []
        getattr(t, "warm", lambda: None)()
        for n in range(args.rounds):
            for i, (lang, said, pcm) in enumerate(clips):
                start, heard, failed = time.perf_counter(), "", ""
                try:
                    heard = t.transcribe(pcm).text
                except Exception as e:  # noqa: BLE001 - it is a result
                    failed = f"{type(e).__name__}: {e}"[:90]
                rows.append({"model": model, "round": n + 1, "clip": i + 1, "language": lang, "seconds": round(len(pcm) / 32000, 2),
                             "ms": round((time.perf_counter() - start) * 1000), "words": len(words(said)), "wrong": wrong(said, heard),
                             "lost": int(len(words(heard)) < 2 <= len(words(said))), "failed": failed})
        return rows

    with ThreadPoolExecutor(3) as pool:
        rows = [r for got in pool.map(one, args.models.split(",")) for r in got]
    for m in args.models.split(","):
        mine = [r for r in rows if r["model"] == m and not r["failed"]]
        bad = [r["failed"] for r in rows if r["model"] == m and r["failed"]]
        if mine:
            ms, share = sorted(r["ms"] for r in mine), {}
            for lang in dict.fromkeys(c[0] for c in clips):
                some = [r for r in mine if r["language"] == lang]
                share[lang] = f"{sum(r['wrong'] for r in some)}/{sum(r['words'] for r in some)}"
            print(f"{m:44} median {statistics.median(ms):5.0f} ms  worst {ms[-1]:5}  wrong words {share}  lost {sum(r['lost'] for r in mine)}/{len(mine)}  failed {len(bad)}")
        else:
            print(f"{m:44} {bad[:1]}")
    if args.out:
        with open(args.out, "x", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, rows[0], lineterminator="\n")
            w.writeheader()
            w.writerows(rows)


def people(folder: Path) -> list[tuple[str, str, bytes]]:
    out = []
    for lang in ("en", "hi"):
        d = next(folder.glob(f"{lang}_*"))
        there, best = {f.name: f for f in d.rglob("*.wav")}, {}
        for line in (d / "dev.tsv").read_text(encoding="utf-8").splitlines():
            number, name, _, text, _, samples, *_ = line.split("\t")
            if name in there and int(samples) < best.get(number, (10**9,))[0]:
                best[number] = (int(samples), text, there[name])
        for _, text, f in sorted(best.values(), key=lambda x: x[0])[:10]:
            out.append((lang, text, subprocess.check_output(["ffmpeg", "-v", "error", "-i", f, "-ar", "16000", "-ac", "1", "-f", "s16le", "-"])))
    return out


if __name__ == "__main__":
    main()

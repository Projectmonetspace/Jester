"""Do the everyday orders ("Jester, new tab") need no speech model, and does nothing else set one off? Offline.

Requires espeak-ng, flite, ffmpeg and Jester's local Vosk wake files. No microphone, app actions or API keys.
--compare gives every clip to a detector without the orders too, in changing order. --out saves one row per clip: the number
of the sentence in the lists here, never sound. A missed order is ordinary transcription; a wrong one is a failure.
--live N plays every order in N voices to the whole hands-free listener at the speed of speech, and times the end of speech to the command.
Three sets of voices, speeds and sentences. The rules were made with the first two. The third was written before that and played after it.
--piper DIR adds neural voices, made from recordings of many people: en_GB-vctk-medium.onnx and en_US-libritts_r-medium.onnx with their
.json, from huggingface.co/rhasspy/piper-voices, and `pip install piper-tts`. --people a or b takes another half of the speakers.
"""
from __future__ import annotations

import argparse
import array
import csv
import io
import queue
import random
import statistics
import subprocess
import tempfile
import time
import wave
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from pathlib import Path
from types import SimpleNamespace

from jester_core.wake import ORDERS, LocalEars
from jester_desktop.window_commands import SPOKEN

ENGINES = {"e": "espeak-ng", "f": "flite", "vctk": "piper", "libritts": "piper"}
PIPER = {"vctk": ("en_GB-vctk-medium", 109), "libritts": ("en_US-libritts_r-medium", 904)}
FIRST = [("e", v, s) for v in ("en-us", "en-gb", "en-gb-scotland", "en-us+f3") for s in (150, 190)] + \
        [("f", v, s) for v in ("awb", "rms", "slt", "kal16") for s in (1.0, 0.82)]
SECOND = [("e", "en-gb-x-rp", 170), ("e", "en-us+m7", 175), ("e", "en-gb-x-gbclan+f2", 165), ("e", "en-us+f5", 205),
         ("f", "slt", 1.25), ("f", "rms", 0.7), ("f", "awb", 1.2), ("f", "kal", 1.0)]
# What must not set one off: more than an order, the opposite of one, talk about one, and what only sounds like one.
FIRST_OTHER = (
    "new tab and search for cats|open a new tab and go to wikipedia|open a new tab with my email|new table|new tabs|new task|new chat|new tap|"
    "new tab no wait|don't open a new tab|do not open a new tab|never open a new tab|no new tab|close the tab|close the next tab|close the previous tab|"
    "new window|new tab in firefox|open a new document|open a new file|open the new tab settings|next tab and close it|next step|next time|next week|"
    "next page|next slide|next tap|next tab please close|previous page|previous step|previous version|the previous tab was better|reload the app|"
    "reload the page later|reload the page every minute|do not reload the page|don't reload the page|don't refresh the page|refresh my memory|"
    "refresh the data|refresh the page and scroll down|reload the page no wait|reload the page cancel|volume of a sphere|what is the volume|"
    "volume up on my phone|volume up to fifty|volume down a little later|don't turn up the volume|do not turn down the volume|turn up the heat|"
    "turn down the offer|turn up the volume on the tv|turn down the lights|next song by queen|next song on the list is great|what is the next song|"
    "who sang the previous song|don't play the next song|previous song was better|go back to sleep|go back to the email|go back and click send|"
    "go back two pages|don't go back|do not go back|never go back|go bag|go home|go ahead|scroll down to the end|scroll down and click buy|"
    "scroll up and stop|don't scroll down|do not scroll up|control down|slow down|calm down|shut down|sit down|write down the number|stop|stop now|"
    "stop scrolling|stop the song|wait|cancel|pause the song|never mind|reopen the closed ticket|open the closed tab list|send the email|delete the file|"
    "open chrome|minimize chrome|what is the weather|how do i open a new tab|why did the page reload|call it a new tab|text mum i will be back|scroll|"
    "volume|tab|page|song|back|next|previous|open a new account|open a new bank account|buy the next one|book the previous hotel|new tab or new window|"
    "next tab or previous tab|was that the next tab|is there a new tab|a new cab"
).split("|")
SECOND_OTHER = (
    "next step please|the next step|go to the next step|previous stop|next stop|next door|next one|next to me|new job|new pad|new app|new text|new cup|"
    "new type|new top|open a new job|open a new tab later|open two new tabs|open a new tab and close this one|do open a new tab when i say so|"
    "should i open a new tab|new tab but not now|new tab never mind|reload the gun|reload the cage|reload the page if it fails|reload the page and wait|"
    "refresh the page when it changes|refresh my page|refresh the stage|load the page|volume cup|volume app|volume down to ten|volume up and next song|"
    "turn up the volumes|turn up on time|turn down the invitation|turn down the volume at night|turn it up|turn off the volume|next song and volume up|"
    "next son|next long|next strong|next sunday|previous son|previous sunday|previous long meeting|go back pack|go black|go back home|go back and forth|"
    "go back to work|grow back|come back|call back|scroll down a lot|scroll town|scroll up a bit|scroll cup|roll up|roll down|stroll down|fall down|"
    "close the page|reopen the closed case|reopen the closed tab and read it|reopen the clothes tab|open the closed tap|no go back|not the next tab|"
    "don't reopen the closed tab|don't turn up the volume now|do not reload|never scroll down|please don't open a new tab|i said don't go back|"
    "write new tab|type next song|search for new tab|say volume up|remind me to reload the page|find the previous song|what does new tab mean|"
    "play the song go back|email next step to sam|send volume two|book a new cab|call a cab|turn the page|scroll|go"
).split("|")
THIRD = [("e", "en-us+m3", 160), ("e", "en-gb+f4", 180), ("e", "en-029", 165), ("e", "en-gb-x-gbcwmd", 170),
         ("e", "en-us+f2", 145), ("f", "slt", 0.9), ("f", "rms", 1.2), ("f", "awb", 0.75), ("f", "kal16", 1.2)]
THIRD_OTHER = (
    "new lab|new tag|new cab|new map|new dog|new tan|new phone|new day|new song|new ad|new shop|open a new lab|open a new pub|open a new can|"
    "open a new shop|open the new tab bar|open a new tag|a new tub|knew that|you had|do that|next cab|next lab|next tan|next bus|next month|"
    "next year|next month please|next sun|next sum|next some|text sam|text mum|text tom|next dog|reopen the closed lab|reopen the closed shop|"
    "reopen the case|open the closed door|open the clothes shop|return the closed cab|volume of a cup|volumes up|value up|column up|volume off|"
    "volume on|volume one|volume two|volume ten|volume dawn|volume in town|follow up|what is up|get up|sum up|look up|hurry up|clean up|"
    "turn up the heating|turn up the column|turn on the volume|turn up the bass|turn up at seven|turn down the job|turn down the bed|"
    "turn down the value|turn round the volume|turn in the volume|learn the volume|tone down the volume|burn down the village|previous sun|"
    "previous sum|previous one|previous owner|precious song|previous wrong|next wrong|next thong|necks long|sing a song|sad song|"
    "play a long song|play the wrong song|next song in the list please|next song title|scroll on|school up|school down|skull down|crawl up|"
    "crawl down|troll down|call down|cool down|roll it down|scroll around|scroll dawn|scroll downs|score up|stroll up|scroll out|scroll app|"
    "scroll of the dead|put the volume up on monday|when is the next song|who wrote the next song|i hate the next song|"
    "find a new tab for my guitar|order a new tap for the kitchen|is the volume up|was the volume down|not the next song|no volume up|"
    "don't scroll up|never open a new tab|please never scroll down|volume up and stop|next tab and next tab|new tab then scroll down|"
    "scroll down then stop|open a new tab for sam|what is a new tab|tell sam volume up|email mum the next song|open calculator|set a timer|"
    "what time is it|close all tabs|mute|pause|play music|open settings|lock the screen|take a screenshot|send it|delete it|yes|no|okay|"
    "thank you|never mind that|good morning|help"
).split("|")
# These wait for the whole text: a wrong one can lose something, or it is too close to another.
LATER = ["reload the page", "refresh the page", "go back", "previous tab"]
SETS = {"first": (FIRST, [*FIRST_OTHER, *LATER]), "second": (SECOND, [*SECOND_OTHER, *LATER]), "third": (THIRD, [*THIRD_OTHER, *LATER])}


def people(half: str, folder: str, many: int, skip: int = 0) -> list[tuple[str, str, float]]:
    """Speakers of the neural voices, by chance but always the same ones, and none of them in both halves."""
    r, out = random.Random(7), []
    for engine, (_, size) in PIPER.items():
        speakers = list(range(size))
        r.shuffle(speakers)
        half_size = size // 2
        out += [(engine, f"{folder}#{s}", r.choice((0.85, 1.0, 1.15))) for s in (speakers[:half_size] if half == "a" else speakers[half_size:])[skip:skip + many]]
    return out


def others(which: str, voice: tuple[str, str, float]) -> list[tuple[int, str]]:
    """What must not set off an order, numbered. The neural voices say 36 each, by chance from all three lists."""
    if which in SETS:
        return list(enumerate(SETS[which][1], len(ORDERS) + 1))
    everything = [t for t in dict.fromkeys(t for _, texts in SETS.values() for t in texts) if t not in ORDERS]
    return random.Random(f"{which} {voice[0]} {voice[1].rpartition('#')[2]}").sample(list(enumerate(everything, len(ORDERS) + 1)), 36)


@cache
def piper(model: str) -> object:
    from piper_tts import PiperVoice
    return PiperVoice.load(model)


def sound(voice: tuple[str, str, float], text: str) -> bytes:
    engine, name, speed = voice
    if engine in PIPER:
        from piper_tts import SynthesisConfig
        folder, _, speaker = name.rpartition("#")
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            piper(str(Path(folder) / f"{PIPER[engine][0]}.onnx")).synthesize_wav(
                text + ".", w, syn_config=SynthesisConfig(speaker_id=int(speaker), length_scale=speed))
        wav = out.getvalue()
    elif engine == "e":
        wav = subprocess.check_output(["espeak-ng", "-v", name, "-s", str(speed), "--stdout", text])
    else:
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.wav"
            subprocess.run(["flite", "-voice", name, "--setf", f"duration_stretch={speed}", "-t", text, "-o", str(f)], check=True)
            wav = f.read_bytes()
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", "-", "-ar", "16000", "-ac", "1", "-f", "s16le", "-"], input=wav)


def at_the_microphone(pcm: bytes, snr: float, seed: int) -> bytes:
    """A moment before it, the pause that ends a sentence, and the noise of a room."""
    r, a = random.Random(seed), array.array("h", pcm)
    gain = 9000 / max(1, max(map(abs, a)))
    noise = (sum(x * x for x in a) / len(a)) ** 0.5 * gain / 10 ** (snr / 20)
    body = [0.0] * 4800 + [x * gain for x in a] + [0.0] * 11200
    return array.array("h", [max(-32768, min(32767, int(x + r.gauss(0, noise)))) for x in body]).tobytes()


def spoken_by(voice: tuple[str, str, float]) -> str:
    return f"{voice[0]} {voice[1].rpartition('#')[2]}" if voice[0] in PIPER else voice[1]      # never the folder on your computer


def one_voice(job: tuple[str, tuple[str, str, float], float, bool]) -> list[dict]:
    which, voice, snr, compare = job
    sentences, rows = [*enumerate(ORDERS, 1), *others(which, voice)], []
    ears = {"after": LocalEars(shortcuts=SPOKEN, orders=ORDERS)}
    if compare:
        ears["before"] = LocalEars(shortcuts=SPOKEN)
    for i, (clip, text) in enumerate(sentences):
        pcm = at_the_microphone(sound(voice, "Jester, " + text), snr, i)
        heard, ms = {}, {}
        for k in sorted(ears, reverse=bool(i % 2)):
            start = time.perf_counter()
            heard[k] = ears[k].hear(pcm)
            ms[k] = (time.perf_counter() - start) * 1000
        got = heard["after"].shortcut.removeprefix("jester ")
        order = i < len(ORDERS)
        outcome = ("hit" if order else "local") if got == text else "wrong" if got else "miss" if order else "fallback"
        same = len({(h.kind, h.named) for h in heard.values()}) == 1 if compare else ""
        rows.append({"set": which, "engine": ENGINES[voice[0]], "voice": spoken_by(voice), "speed": voice[2], "snr_db": snr, "clip": clip,
                     "eligible": order, "seconds": round(len(pcm) / 32000, 2), "outcome": outcome,
                     "taken_for": ORDERS.index(got) + 1 if outcome == "wrong" and got in ORDERS else "", "wake_same": same,
                     "before_ms": round(ms["before"], 2) if compare else "", "after_ms": round(ms["after"], 2)})
    for e in ears.values():
        e.close()
    return rows


class Room:
    """A microphone that gives each sentence at the speed of speech."""

    def __init__(self) -> None:
        self.blocks: list[bytes] = []
        self.next = time.monotonic()

    def start(self) -> None:
        pass

    stop = start

    def say(self, pcm: bytes) -> None:
        self.blocks += [pcm[i:i + 960] for i in range(0, len(pcm) - 959, 960)]

    def read(self, timeout: float = 0.2) -> bytes:
        self.next = max(self.next, time.monotonic() - 0.2) + 0.03
        time.sleep(max(0.0, self.next - time.monotonic()))
        return self.blocks.pop(0) if self.blocks else QUIET


QUIET = array.array("h", [random.Random(1).randint(-20, 20) for _ in range(480)]).tobytes()


def live_voice(job: tuple[str, tuple[str, str, float], float, bool]) -> list[dict]:
    from jester_core.config import load
    from jester_desktop import listen
    which, voice, snr, _ = job
    listen.clouds = lambda cfg: ["a service"]         # as with an online speech model; this one is asked in place of it
    sent, got, rows, text = [], queue.Queue(), [], ""

    class Service:
        def transcribe(self, pcm: bytes, partial: object = None) -> SimpleNamespace:
            sent.append(len(pcm))
            return SimpleNamespace(text="Jester, " + text)

    room, ears = Room(), LocalEars(shortcuts=SPOKEN, orders=ORDERS)
    hf = listen.HandsFree(load(None), shortcuts=SPOKEN, orders=ORDERS, mic=room, ears=ears, transcriber=Service(),
                          on_command=lambda said: got.put((said, time.monotonic())), on_ignored=lambda t: got.put(("", 0.0)))
    assert hf.start()
    said_too = [t for t in SECOND_OTHER if t not in ORDERS][sum(map(ord, voice[1])) % 6::6]      # another sixth in each voice
    for i, text in enumerate([*ORDERS, *said_too]):
        before = len(sent)
        room.say(at_the_microphone(sound(voice, "Jester, " + text), snr, i))
        said, at = got.get(timeout=20)
        hf.close_window()                             # each one stands alone: no follow-up time
        rows.append({"set": which, "engine": ENGINES[voice[0]], "voice": spoken_by(voice), "speed": voice[2], "snr_db": snr, "clip": i + 1,
                     "order": int(i < len(ORDERS)), "outcome": "ignored" if not said else "sent" if len(sent) > before else "local" if said == text else "wrong",
                     "end_to_command_ms": round((at - said.moments.at["spoken"]) * 1000, 1) if said else ""})
    hf.stop()
    ears.close()
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", choices=[*SETS, "all"], default="third")
    parser.add_argument("--snr", type=float, default=40.0, help="how far the voice is above the noise, in dB")
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--piper", default="", metavar="DIR")
    parser.add_argument("--people", choices=["a", "b"], default="b")
    parser.add_argument("--speakers", type=int, default=20, help="of each of the two neural voice sets")
    parser.add_argument("--skip", type=int, default=0, help="leave out this many of each first, as they were heard before")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--live", type=int, default=0, metavar="VOICES")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    voices = [(f"people {args.people}", v) for v in people(args.people, args.piper, args.speakers, args.skip)] if args.piper else \
        [(s, v) for s in (SETS if args.set == "all" else [args.set]) for v in SETS[s][0]]
    jobs = [(s, v, args.snr, args.compare) for s, v in voices]
    if args.live:
        jobs = jobs[::max(1, len(jobs) // args.live)][:args.live]
    with ProcessPoolExecutor(args.jobs) as pool:
        rows = [r for got in pool.map(live_voice if args.live else one_voice, jobs) for r in got]
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, rows[0], lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
    if args.live:
        ms = sorted(r["end_to_command_ms"] for r in rows if r["outcome"] == "local")
        print(f"live: {len(ms)}/{len(rows)} orders local, {sum(r['outcome'] == 'wrong' for r in rows)} wrong; end of speech to the command, "
              f"median {statistics.median(ms):.0f} ms, p95 {ms[-(-95 * len(ms) // 100) - 1]:.0f}, worst {ms[-1]:.0f}")
        return
    for s in dict.fromkeys(r["set"] for r in rows):
        mine = [r for r in rows if r["set"] == s]
        orders = [r for r in mine if r["eligible"]]
        print(f"{s}: {sum(r['outcome'] == 'hit' for r in orders)}/{len(orders)} orders local, {sum(r['outcome'] == 'wrong' for r in mine)} wrong "
              f"in {len(mine)} clips, median final decode of an order {statistics.median(r['after_ms'] for r in orders):.0f} ms")
        if args.compare:
            print(f"  without the orders {statistics.median(r['before_ms'] for r in orders):.0f} ms; "
                  f"waking or stopping differs in {sum(not r['wake_same'] for r in mine)}")
        texts = {(spoken_by(j[1]), n): t for j in jobs if j[0] == s for n, t in [*enumerate(ORDERS, 1), *others(s, j[1])]}
        for r in mine:
            if r["outcome"] == "wrong":
                print("  wrong:", r["voice"], r["speed"], texts[r["voice"], r["clip"]], "→", [*ORDERS][r["taken_for"] - 1] if r["taken_for"] else "a window command")


if __name__ == "__main__":
    main()

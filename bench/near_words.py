"""Common words that sound close to the words of the everyday orders: "orders_near" in spec/wake.json.

The recogniser for "Jester, new tab" only knows the words it is given, and takes "new job" for "new tab" if "job" is not one of them.
Needs the English wake files, and `pip install cmudict wordfreq`, only for this script. Prints the list as JSON; --write puts it in.
"""
from __future__ import annotations

import argparse
import json
from functools import cache
from pathlib import Path

import cmudict
import wordfreq
from jester_core import wake

VOWELS = set("AA AE AH AO AW AY EH ER EY IH IY OW OY UH UW".split())
VOICED = [set(p.split()) for p in ("B P", "D T", "G K", "V F", "Z S", "ZH SH", "JH CH", "DH TH")]
ALIKE = [set(p.split()) for p in ("AE EH", "AA AO AH", "IH IY EH", "UH UW", "OW AO", "M N NG", "L R W", "AW AO AA", "AH UH", "T K P", "D G B",
                                  "S SH F TH", "EY EH IH")]
GAP = 0.8                        # a sound too many or too few
RUDE = {"fuck", "sex", "damn", "shit", "ass"}
SAME = {"next": {"neck", "nick"}}      # said in one go, "next song" is "neck song": with these it was heard in 1 of 40, without in 31
WORDS = cmudict.dict()


# Further apart by the rules below, and still taken for it in spoken tests (docs/data/wake-look-alikes-0.13.csv).
HEARD = {"tab": ["job", "jobs", "jab", "time", "term"]}


@cache
def sounds(word: str) -> list[tuple[str, ...]]:
    return [tuple(p.rstrip("012") for p in s) for s in WORDS.get(word, [])]


def swap(a: str, b: str) -> float:
    if a == b:
        return 0
    if any({a, b} <= p for p in VOICED):
        return 0.5
    if any({a, b} <= p for p in ALIKE):
        return 0.6
    return 1 if (a in VOWELS) == (b in VOWELS) else 1.5


def apart(a: tuple[str, ...], b: tuple[str, ...]) -> float:
    row = [j * GAP for j in range(len(b) + 1)]
    for i, x in enumerate(a, 1):
        last, row = row, [i * GAP]
        for j, y in enumerate(b, 1):
            row.append(min(last[j] + GAP, row[j - 1] + GAP, last[j - 1] + swap(x, y)))
    return row[-1]


def near(word: str, common: list[str], many: int) -> list[str]:
    mine = sounds(word)
    limit = 1.9 if max(map(len, mine)) <= 4 else 2.8
    found = []
    for other in common:
        d = min(apart(a, b) for a in mine for b in sounds(other))
        # 0.5 is "tap" for "tab": nobody can tell them apart, and nobody orders a new tap from a computer.
        if other != word and other not in SAME.get(word, ()) and 0.5 < d <= limit:
            found.append((d - 0.08 * wordfreq.zipf_frequency(other, "en"), other))
    best = [w for _, w in sorted(found)[:many]]
    return best + [w for w in HEARD.get(word, []) if w not in best]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--many", type=int, default=36, help="for each word")
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    ears = wake.LocalEars()
    common = [w for w in wordfreq.top_n_list("en", 12000) if w.isalpha() and wordfreq.zipf_frequency(w, "en") >= 3.6
              and sounds(w) and ears.engine.knows(w) and w not in RUDE]
    ears.close()
    said = dict.fromkeys(w for o in wake.ORDERS for w in o.split() if w not in ("a", "the"))
    got = {w: " ".join(near(w, common, args.many)) for w in said}
    print(json.dumps(got, indent=1))
    if args.write:
        f = Path(__file__).parent.parent / "spec" / "wake.json"
        doc = json.loads(f.read_text(encoding="utf-8"))
        doc["english"]["orders_near"] = got
        f.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

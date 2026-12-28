"""Score desktop routing without a model, browser, telemetry or private input."""
import argparse
import csv
import json
import subprocess
import sys
import time
from pathlib import Path

TEAM = (
    "Compare Jester and OpenUltron", "Compare Firefox vs Chrome", "Compare Python versus Rust",
    "Compare the features of Jester and OpenUltron", "Compare admission prices at the Louvre and the Prado",
    "Which closes later, the British Museum or the National Gallery?",
    "Check the weather in Pune and Delhi", "Find weekly rates at https://one.org and https://two.org",
    "Please compare LibreOffice and OnlyOffice.", "Compare Android Studio and Visual Studio Code",
    "Find me 50 leads on Google Maps in Pune and Mumbai", "Find public business listings on Google Maps in London and Leeds",
    "Pune aur Delhi ka mausam batao", "मुंबई और पुणे का मौसम बताओ",
    "Compare flights to Tokyo and Osaka", "Check opening hours for the Louvre and the Prado",
)
SINGLE = (
    "Compare my files and prices", "Check opening and closing hours at the Louvre", "Minimize Chrome and Firefox",
    "Check museum hours", "Check prices and buy tickets", "Find show times and then open Chrome",
    "Compare admission prices at A and B without swarm", "Find the nearest museum and save the hours",
    "Compare two numbers", "Copy this and that", "Compare Jester and Jester", "Compare it and that",
    "Compare Alice and Bob in my contacts", "Compare Chrome and Firefox, no wait",
    "Compare prices in Delhi and Pune and add them to Excel", "Compare the prices for A and B and message Sam",
    "Find public business listings on Google Maps in Pune and Mumbai then email them",
    "Compare Chrome and Firefox and minimize Firefox", "Compare X and Y offline", "Compare prices here and there",
    "Compare opening hours for the same two again", "Check prices for flights and hotels in Rome",
    "Compare A and B on the intranet", "Compare prices at A and B using credentials",
    "Don't compare prices at A and B", "Compare costs for Alice and Bob in payroll",
    "Compare hotel prices for Pune and Delhi, actually cancel", "Pune aur Delhi ka mausam mat batao",
    "Find leads in Pune", "Compare prices in Pune and then use the cheaper one", "What about the second one?",
    "Go back", "Compare 3 and 5", "Compare two and three", "Compare Chrome and Firefox for me personally",
)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--cases", type=Path, help="Additional labeled JSON fixture to score instead of the original cases")
    args = p.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf8")) if args.cases else {"team": TEAM, "single": SINGLE}
    root = args.root.resolve()
    sys.path[:0] = [str(root / part) for part in ("desktop", "core")]
    from jester_desktop.background import automatic_research
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=root).strip()
    with args.out.open("x", newline="", encoding="utf8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["revision", "id", "expected", "actual", "mean_us", "cpu_us"])
        for expected, examples in [(True, cases["team"]), (False, cases["single"])]:
            for i, case in enumerate(examples, 1):
                decision = automatic_research(case)
                cpu, start = time.process_time_ns(), time.perf_counter_ns()
                for _ in range(100):
                    automatic_research(case)
                wall_ns, cpu_ns = time.perf_counter_ns() - start, time.process_time_ns() - cpu
                writer.writerow([revision, ("T" if expected else "S") + str(i), int(expected),
                                 int(decision), round(wall_ns / 100000, 3), round(cpu_ns / 100000, 3)])


if __name__ == "__main__":
    main()

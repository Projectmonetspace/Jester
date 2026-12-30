"""Local iCalendar briefing. Includes parser import in the first trial only."""
import argparse
import csv
import tempfile
import time
from datetime import date
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder, args.out.open("x", newline="") as f:
        source = Path(folder) / "calendar.ics"
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(("events", "run", "wall_ms", "cpu_ms", "included", "skipped"))
        for size in (100, 1000):
            events = [f"BEGIN:VEVENT\nUID:{i}\nSUMMARY:Meeting {i}\nDTSTART:20261230T103000\n"
                      "DTEND:20261230T113000\nEND:VEVENT\n" if i % 10 == 0 else
                      f"BEGIN:VEVENT\nUID:{i}\nSUMMARY:Earlier {i}\nDTSTART:20261229T090000\nEND:VEVENT\n"
                      for i in range(size)]
            source.write_text("BEGIN:VCALENDAR\nVERSION:2.0\n" + "".join(events) + "END:VCALENDAR\n", encoding="utf-8")
            for run in range(6):
                start, cpu = time.perf_counter(), time.process_time()
                from jester_desktop.briefing import read
                agenda = read(source, date(2026, 12, 30))
                notes = agenda.notes()
                wall, used = time.perf_counter() - start, time.process_time() - cpu
                writer.writerow((size, run, round(wall*1000, 3), round(used*1000, 3), len(agenda.entries), agenda.skipped))
                assert not agenda.skipped and notes.count("Follow-up") == len(agenda.entries) == size // 10


if __name__ == "__main__":
    main()

"""Local synthetic workbook trial. No browser or model. Includes the first openpyxl import."""
import argparse
import csv
import tempfile
import time
from pathlib import Path

from jester_desktop.listing_export import Listings
from jester_desktop.research_route import ListingEvidence


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--out", required=True, type=Path)
    path = args.parse_args().out
    with tempfile.TemporaryDirectory() as home, path.open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("trial", "rows", "match_ms", "export_ms", "export_cpu_ms", "readback_ms", "bytes", "ok"))
        for trial in range(6):
            rows = []
            start = time.perf_counter()
            for city in ["Pune", "Mumbai"]:
                evidence = ListingEvidence(city, 50)
                source = [f"Example {i:02d} | {i} Sample Street, {city}" for i in range(50)]
                evidence.read("https://www.google.com/maps/search/", "\n".join(source).replace("|", ""))
                evidence.supported("\n".join(source))
                rows.extend(evidence.matches)
            results = Listings(tuple(rows), 100)
            out = Path(home) / f"sample{trial}.xlsx"
            ready, cpu = time.perf_counter(), time.process_time()
            results.write(out)
            saved, used = time.perf_counter(), time.process_time() - cpu
            from openpyxl import load_workbook
            book = load_workbook(out, read_only=True, data_only=True)
            try:
                ok = len(rows) == 100 and list(book["Listings"].values)[1:] == rows
            finally:
                book.close()
            times = (ready-start, saved-ready, used, time.perf_counter()-saved)
            writer.writerow((trial, len(rows), *(round(v*1000, 3) for v in times), out.stat().st_size, int(ok)))
            assert ok


if __name__ == "__main__":
    main()

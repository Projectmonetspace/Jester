"""Local scheduling cost and interruption delay for paired jobs. No device or provider calls."""
import csv
import sys
import threading
import time
from types import SimpleNamespace

from jester_core.loop import AgentControl
from jester_desktop.background import Background
from jester_desktop.capacity import Admission


def run():
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["case", "round", "iterations", "elapsed_ns", "thread_cpu_ns", "release_to_return_ns"])
    primary = SimpleNamespace(control=AgentControl(), current=True, ui=None)
    session = SimpleNamespace(background=primary, cfg=SimpleNamespace(browser={}))
    guard = Admission()
    other = SimpleNamespace(doing="Checking", session=session, admission=guard)
    for case in ("first_done", "healthy", "recover", "stop"):
        for i in range(10):
            primary.current = case != "first_done"
            control, ready = AgentControl(), threading.Event()
            deadline = time.monotonic() + 5
            guard.memory_at = time.monotonic()  # admission reads are shared during this sample
            guard.until = 0
            released = []
            count = 1000
            if case in ("stop", "recover"):
                count = 1
                guard.report_ui_delay(0.75)

                def interrupt():
                    while not other.doing.startswith("Waiting") and time.monotonic() < deadline:
                        ready.wait(.001)
                    released.append(time.perf_counter_ns())
                    if case == "stop":
                        control.stop()
                    else:
                        primary.current = False

                thread = threading.Thread(target=interrupt)
                thread.start()
            wall, cpu = time.perf_counter_ns(), time.thread_time_ns()
            for _ in range(count):
                Background._wait_for_capacity(other, control, deadline)
            end, used = time.perf_counter_ns(), time.thread_time_ns()-cpu
            if count == 1:
                thread.join()
                assert released and released[0] <= end
            assert control.stopped == (case == "stop") and other.doing == "Checking"
            out.writerow([case, i, count, end-wall, used, end-released[0] if released else ""])


if __name__ == "__main__":
    run()

"""Measure parsed, native commands in a fresh Xvfb. Never use a person's display."""
import csv
import os
import subprocess
import sys
import tempfile
import time


def trial():
    from Xlib import X, Xutil
    from Xlib.display import Display
    from jester_desktop import unix_windows, window_commands

    display = Display()
    root = display.screen().root
    clients = display.intern_atom("_NET_CLIENT_LIST_STACKING")
    wm = subprocess.Popen(["openbox", "--sm-disable"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    editor = None
    try:
        end = time.monotonic() + 10
        while root.get_full_property(clients, X.AnyPropertyType) is None:
            if time.monotonic() > end:
                raise RuntimeError("Openbox did not start")
            time.sleep(.05)
        editor = subprocess.Popen(["mousepad", "--disable-server"], stdout=subprocess.DEVNULL)
        handle = None
        while not handle:
            for wid in root.get_full_property(clients, X.AnyPropertyType).value:
                w = display.create_resource_object("window", int(wid))
                if (w.get_wm_class() or [""])[-1].lower() == "mousepad" and w.get_wm_state():
                    handle = w
            if time.monotonic() > end:
                raise RuntimeError("Mousepad window did not appear")
            time.sleep(.05)
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(["round", "command", "repeat", "elapsed_ns", "cpu_ns", "confirmed"])
        for n in range(11):
            for action, wanted in [("minimize", Xutil.IconicState), ("restore", Xutil.NormalState)]:
                text = f"Jester, {action} the Mousepad window."
                for repeat in (0, 1):
                    start, cpu = time.perf_counter_ns(), time.process_time_ns()
                    item, = window_commands.commands(text, unix=True)
                    res = unix_windows.run(item, [], lambda: False)
                    elapsed, used = time.perf_counter_ns()-start, time.process_time_ns()-cpu
                    ok = (res.ok and bool(res.data.get("already")) == bool(repeat) and
                          handle.get_wm_state().state == wanted and editor.poll() is None)
                    writer.writerow([n, action, repeat, elapsed, used, int(ok)])
                    if not ok:
                        raise RuntimeError(res.error or "Unexpected result")
    finally:
        for proc in (editor, wm):
            if proc and proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
        display.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--child"] and os.environ.get("JESTER_X11_TRIAL") == os.environ.get("HOME"):
        trial()
    else:
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, HOME=tmp, JESTER_X11_TRIAL=tmp, XDG_SESSION_TYPE="x11", GDK_BACKEND="x11",
                       NO_AT_BRIDGE="1", GSETTINGS_BACKEND="memory", XDG_CONFIG_HOME=tmp+"/cfg",
                       XDG_DATA_HOME=tmp+"/data", XDG_CACHE_HOME=tmp+"/cache", XDG_RUNTIME_DIR=tmp)
            subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 1366x768x24 -noreset", "dbus-run-session", "--",
                            sys.executable, __file__, "--child"], check=True, env=env)

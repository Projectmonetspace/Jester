"""Entry point of the packaged desktop app (PyInstaller). Double-clicked, it stays running (`jester app`);
setup opens first when no model is set up. With arguments it is the `jester` command."""
import multiprocessing
import sys

from jester_desktop.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())

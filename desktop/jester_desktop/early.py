"""Commands that begin while you are still speaking: "Jester, open Chrome and …" opens Chrome at the "and", and "Jester, open
Chrome" as soon as you have said it, before any speech model was asked.

Only this computer listens (jester_core.wake); no sound is sent for it. What may begin is decided by jester_core.clauses, and
again by the safety rules in Session.begin_early. Everything here can fail without harm: the whole sentence comes afterwards.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any

from jester_core import clauses
from jester_core.stats import Moments, Said
from jester_core.voice import SAMPLE_RATE

log = logging.getLogger(__name__)
LONGEST_S = 6.0                                  # an order to open an app is long over by then
PIECE = int(0.12 * SAMPLE_RATE) * 2              # catching up goes in small pieces, so every step of it is seen


class EarlyListener:
    """One sentence at a time. begin() and feed() come from the microphone's thread and never wait."""

    def __init__(self, apps: Callable[[], Sequence[str]], on_app: Callable[[Said], None]) -> None:
        self.apps, self.on_app = apps, on_app
        self._blocks: queue.Queue[bytes | None] | None = None
        self._cancel = threading.Event()

    @property
    def listening(self) -> bool:
        return self._blocks is not None

    def begin(self, ears: Any, sentence: int, pcm16: bytes) -> None:
        """pcm16: the sentence so far, from where the wake word ended."""
        self.drop()                               # this one starts the command again: what the other heard no longer counts
        self._blocks = blocks = queue.Queue()
        self._cancel = cancel = threading.Event()
        blocks.put(pcm16)
        threading.Thread(target=self._run, args=(ears, sentence, blocks, cancel), name="jester-early", daemon=True).start()

    def feed(self, block: bytes) -> None:
        blocks = self._blocks
        if blocks is not None:
            blocks.put(block)

    def end(self) -> None:
        """The sentence is over: from now on its whole text counts."""
        blocks, self._blocks = self._blocks, None
        if blocks is not None:
            blocks.put(None)

    def drop(self) -> None:
        """It was not a command after all."""
        self._cancel.set()
        blocks, self._blocks = self._blocks, None
        if blocks is not None:
            blocks.put(b"")

    def _run(self, ears: Any, sentence: int, blocks: queue.Queue[bytes | None], cancel: threading.Event) -> None:
        both: tuple[Any, ...] = ()
        try:
            have = list(self.apps())
            both = ears.streams(clauses.grammar(have)) or ()
            if not both:
                return
            early, at, waiting = clauses.Early(have), 0, b""

            def go(app: int | None) -> None:
                if app is not None and not cancel.is_set():
                    log.info("early: opening %s", have[app])
                    now = time.monotonic()
                    self.on_app(Said(have[app], sentence, Moments(heard=now, text=now)))
            while not cancel.is_set() and not early.over and at / 2 / SAMPLE_RATE < LONGEST_S:
                if not waiting:
                    block = blocks.get()
                    if block is None:
                        go(early.end())
                    if not block:
                        return
                    waiting = block
                piece, waiting = waiting[:PIECE], waiting[PIECE:]
                at += len(piece)
                suggested, dictated = (s.feed(piece) for s in both)
                go(early.feed(suggested, dictated, at / 2 / SAMPLE_RATE))
        except Exception:  # noqa: BLE001 - the whole sentence is still to come
            log.warning("listening ahead failed", exc_info=True)
        finally:
            for s in both:
                s.close()
            if self._blocks is blocks:
                self._blocks = None

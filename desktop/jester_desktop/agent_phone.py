"""The paired phone, as a connected program sees and uses it (jester_phone_observe, jester_phone_act).

The phone decides: it asks you there, for a time; it does each step by its own rules and asks for what leaves a mark; Stop on its pill
ends it. Here is only the way to it. Nothing runs and nothing is sent between two requests. No model is asked on either side.
"""
from __future__ import annotations

import base64
import binascii
import logging
import queue
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from jester_core import privacy
from jester_core.datatypes import Element, Observation

from . import agent_tools, agent_work
from .agent_eyes import MOST_LINES, MOST_TEXT, Look, Refused, View, line
from .agent_work import Work

log = logging.getLogger(__name__)
ASK_S = 62.0                # your answer on the phone
WORK_S = 90.0               # steps, and what the phone asks you about them
MAX_PICTURE = 1_500_000
_DO = {"tap": "tap", "long_press": "long press"}
WHY_NOT = {"denied": "The user didn't allow it on the phone.", "expired": "The user didn't answer on the phone within a minute. Ask them to open Jester there.",
           "unavailable": "The phone can't now: Jester's accessibility service is off there, it is locked, in “Show me” mode, or busy with a task.",
           "off": "The user ended it on the phone, or the time they allowed is over."}


@dataclass
class Line:
    """The way to one phone for one program, while you allow it there."""
    who: str
    id: str = field(default_factory=lambda: secrets.token_hex(8))
    state: str = "new"                      # pending | on | over
    until: float = 0.0
    n: int = 0
    box: "queue.Queue[dict[str, Any]]" = field(default_factory=queue.Queue)


class Phones:
    """One for all programs. One request at a time for each phone."""

    def __init__(self, together: Any) -> None:
        self.together = together
        self.lines: dict[tuple[str, str], Line] = {}         # (program, phone)
        self.one = threading.Lock()
        together.hands = self.heard

    def heard(self, who: str, msg: dict[str, Any]) -> None:
        for at in list(self.lines.values()):
            if at.id == msg.get("id") and at.who == who:
                if msg["t"] == "hands_state" and msg.get("state") == "off":
                    at.state = "over"
                at.box.put(msg)

    def end(self, program: str) -> None:
        """Its access is over, or it may not use the phone any more."""
        for key, at in list(self.lines.items()):
            if key[0] == program:
                del self.lines[key]
                at.state = "over"
                at.box.put({"t": "hands_state", "state": "off"})
                self.together.peers.send(at.who, {"t": "hands_stop", "id": at.id})

    def allowed(self, program: str, who: str) -> bool:
        at = self.lines.get((program, who))
        return at is not None and at.state == "on" and time.monotonic() < at.until

    def _hear(self, at: Line, kind: str, cancel: threading.Event, seconds: float, n: int = 0) -> dict[str, Any] | str:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if cancel.is_set():
                return "cancelled"
            if not self.together.peers.connected(at.who):
                return "away"
            try:
                msg = at.box.get(timeout=0.1)
            except queue.Empty:
                continue
            if msg.get("t") == "hands_state" and msg.get("state") == "off":
                return "off"
            if msg.get("t") == kind and (kind != "hands_did" or msg.get("n") == n):
                return msg
        return "late"

    def open(self, program: str, name: str, who: str, cancel: threading.Event, say: Any) -> Line | str:
        """The line, after your yes on the phone if it isn't there yet. Or why not."""
        key = (program, who)
        if self.allowed(program, who):
            return self.lines[key]
        at = self.lines[key] = Line(who)
        say("awaiting_phone_approval")
        if not self.together.peers.send(who, {"t": "hands_request", "id": at.id, "who": name[:60]}):
            return "The phone isn't connected right now."
        end = time.monotonic() + ASK_S
        quick = 8.0                     # an older Jester on the phone doesn't know this request
        while True:
            got = self._hear(at, "hands_state", cancel, min(quick, max(0.1, end - time.monotonic())))
            if isinstance(got, str):
                self.lines.pop(key, None)
                self.together.peers.send(who, {"t": "hands_stop", "id": at.id})
                return {"cancelled": "It was cancelled.", "away": "The phone isn't connected any more.", "off": WHY_NOT["off"]}.get(
                    got, WHY_NOT["expired"] if quick > 8 else "The phone didn't answer. Jester there may be too old for this: update it.")
            state = got.get("state")
            if state == "pending":
                quick = ASK_S
            elif state == "on":
                at.state, at.until = "on", time.monotonic() + max(0.0, min(3600.0, float(got.get("left_s") or 0)))
                return at
            else:
                self.lines.pop(key, None)
                return WHY_NOT.get(str(state), WHY_NOT["unavailable"])

    def ask(self, at: Line, what: dict[str, Any], cancel: threading.Event) -> dict[str, Any] | str:
        at.n += 1
        n = at.n
        if not self.together.peers.send(at.who, {"t": "hands_do", "id": at.id, "n": n, **what}):
            return "The phone isn't connected right now."
        got = self._hear(at, "hands_did", cancel, WORK_S, n)
        if isinstance(got, dict):
            return got
        self.together.peers.send(at.who, {"t": "hands_cancel", "id": at.id, "n": n})
        # What was sent may have been done: it is never sent again by itself.
        return {"cancelled": "It was cancelled.", "away": "The phone isn't connected any more, so Jester can't tell whether it was done. Look at the phone first.",
                "off": WHY_NOT["off"]}.get(got, "The phone didn't answer in time, so Jester can't tell whether it was done. Look first.")


def _phones(host: Any) -> Phones:
    if host.phones is None:
        host.phones = Phones(host.runner.together)
    return host.phones


# ------------------------------------------------------------------------------------------ the tools, as requests

def request(session: Any, name: str, args: dict[str, Any], epoch: int, Ticket: Any) -> Any:
    """A Ticket, or what to answer when there can't be one. ValueError: it makes no sense."""
    host, p = session.host, session.program
    if not host.phone_ready(p):
        return {"state": "unavailable", "reason": "The phone the user chose isn't connected now."}
    if name == "jester_phone_observe":
        if set(args) - {"detail", "since"} or args.get("detail", "auto") not in agent_tools.DETAILS:
            raise ValueError("Say which detail: auto, elements, image or both.")
        since = args.get("since")
        ask: dict[str, Any] = {"detail": args.get("detail", "auto"), **({"since": agent_work._name(since, 12)} if since is not None else {})}
        said = "Look at the phone"
    else:
        steps = args.get("steps")
        observe = args.get("observe", "auto" if host.shares(p) in ("after", "live") else "none")
        if set(args) - {"steps", "view", "observe"} or not isinstance(steps, list) or not 1 <= len(steps) <= agent_tools.MAX_STEPS \
                or observe not in ("none", *agent_tools.DETAILS):
            raise ValueError("That isn't a list of steps Jester knows.")
        view = session.view(args.get("view"), phone=True)
        made = [_step(s, view) for s in steps]
        ask = {"detail": observe, "steps": [a for a, _ in made], "view": view.name if view is not None else ""}
        said = "On the phone: " + "; ".join(words for _, words in made)
    t = Ticket(session, "phone", Work(said, lane="phone"), epoch)
    t.ask = ask
    return t


def _step(step: Any, view: Any) -> tuple[dict[str, Any], str]:
    known = agent_tools._PHONE_STEP["properties"]
    if not isinstance(step, dict) or set(step) - set(known) or step.get("do") not in known["do"]["enum"]:
        raise ValueError(f"Jester doesn't know this step. “do” is one of: {', '.join(known['do']['enum'])}.")
    do, where = step["do"], agent_tools._place(step, view)
    on = agent_tools._called(step, view)
    if do in _DO:
        if where is None:
            raise ValueError("A tap needs an element, or x and y.")
        return {"action": do, "target": where}, f"{_DO[do]} {on}"
    if do == "swipe":
        if step.get("direction") not in ("up", "down", "left", "right"):
            raise ValueError("A swipe needs a direction.")
        return {"action": "swipe", "direction": step["direction"], **({"target": where} if where else {})}, f"swipe {step['direction']}"
    if do == "type":
        text, submit, clear = step.get("text"), step.get("submit", False), step.get("clear", False)
        if not isinstance(text, str) or not 0 < len(text) <= 1000 or not text.replace("\n", " ").isprintable() or not isinstance(submit, bool) or not isinstance(clear, bool):
            raise ValueError("That text can't be typed.")
        return {"action": "type", "text": text, **({"target": where} if where else {}), **({"submit": True} if submit else {}), **({"clear": True} if clear else {})}, \
            f"type “{text}”" + (f" into {on}" if on else "") + (" and press Enter" if submit else "")
    if do == "wait":
        return {"action": "wait", "ms": int(agent_tools._number(step.get("seconds", 0.5), 10, 0.1) * 1000)}, "wait"
    if do == "open_app":
        name = agent_work._name(step.get("app"))
        return {"action": "open_app", "name": name}, f"open {name}"
    return {"action": do}, do


# ------------------------------------------------------------------------------------------ one request, in a thread of its own

def do(eyes: Any, t: Any) -> Look | Refused:
    p, phones = t.session.program, _phones(eyes.host)
    while not phones.one.acquire(timeout=0.1):
        if t.cancel.is_set():
            return Refused("It was cancelled.")
    try:
        if t.cancel.is_set():
            return Refused("It was cancelled.")

        def say(stage: str) -> None:
            t.outcome["stage"] = stage
        at = phones.open(p.id, p.name, p.phone, t.cancel, say)
        t.outcome.pop("stage", None)
        if isinstance(at, str):
            return Refused(at)
        got = phones.ask(at, {**{k: v for k, v in t.ask.items() if k != "own"}, "edge": eyes.parts[0]}, t.cancel)
    finally:
        phones.one.release()
    if isinstance(got, str):
        return Refused(got)
    done, why, steps = got.get("done"), str(got.get("why") or "")[:300], t.ask.get("steps")
    screen = got.get("screen")
    look = _look(eyes, t, screen) if isinstance(screen, dict) else Look({})
    if steps is None:
        return Refused(f"{why[:1].upper()}{why[1:]}." if why else "The phone showed nothing.") if why or not isinstance(screen, dict) else look
    done = done if type(done) is int and 0 <= done <= len(steps) else 0
    look.ok = not why and done == len(steps)
    look.payload = {"device": "android", "summary": f"{done} step{'' if done == 1 else 's'} done" if look.ok else f"{done} of {len(steps)} steps done. Not done: {why}",
                    **({"changed": got.get("changed") is True} if look.ok else {}), **look.payload}
    return look


def _look(eyes: Any, t: Any, got: dict[str, Any]) -> Look:
    """What the phone sent, checked: it is another computer's word."""
    name = str(got.get("view") or "")[:12]
    if got.get("unchanged") is True and name in t.session.phone_views:
        old = t.session.phone_views[name]
        return Look({"view": name, "app": old.seen.app[:80], "unchanged": True})
    try:
        w, h = int(got["width"]), int(got["height"])
        elements = [Element.from_dict(e) for e in got.get("elements") or () if isinstance(e, dict)][:200]
        if not 0 < w <= 20_000 or not 0 < h <= 20_000:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return Look({"screen": "The phone's answer about its screen made no sense."})
    obs = privacy.clean_screen(Observation("android", w, h, elements, app=str(got.get("app") or "")[:120], window_title=str(got.get("window") or "")[:200], a11y_available=bool(elements)))
    detail = t.ask.get("detail", "auto")
    view = View(name, obs, (0, 0, w, h))
    out: dict[str, Any] = {"device": "android", "view": name, "app": obs.app[:80], **({"window": privacy.clean(obs.window_title)[:160]} if obs.window_title else {})}
    image = None
    pic = got.get("picture")
    if isinstance(pic, dict) and pic.get("mime") in ("image/jpeg", "image/png", "image/webp") and isinstance(pic.get("data"), str) and len(pic["data"]) <= MAX_PICTURE:
        try:
            view.size = (int(pic["width"]), int(pic["height"]))
            image = (pic["mime"], base64.b64decode(pic["data"], validate=True))
            out["picture"] = {"width": view.size[0], "height": view.size[1], "shows": "the phone's screen"}
        except (KeyError, TypeError, ValueError, binascii.Error):
            image = view.size = None
    elif detail in ("image", "both") and got.get("pictures") is False:
        out["note"] = "Pictures of the screen are off on the phone, or this app doesn't allow them."
    lines: list[str] = []
    if detail != "image" or image is None:
        used = 0
        for e in elements:
            e = obs.element(e.id) or e
            used += len(said := line(e))
            if len(lines) >= MOST_LINES or used > MOST_TEXT:
                out["more"] = len(elements) - len(lines)
                break
            lines.append(said)
    return Look(out, lines, image, view)

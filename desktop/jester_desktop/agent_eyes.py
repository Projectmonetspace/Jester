"""What a connected program sees of your screen, and how little of it is enough.

It looks only when that program asks, when one of its actions has just been done, or while it follows the live view you allowed. What it
gets is the window in front, unless you allowed the whole screen: its controls as short lines, and a picture where they don't say enough.
Never in it: programs for passwords or money, blocked programs and the ones you left out, Jester's own windows, what lies over the window,
password fields, and numbers and keys that look private (jester_core/privacy.py).
"""
from __future__ import annotations

import base64
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from jester_core import privacy, spec
from jester_core.datatypes import Element, Observation
from jester_core.grounding.som import INTERACTIVE_ROLES
from jester_core.log import mask
from jester_core.observe.frames import encode

from . import agent_tools, agent_work, native
from .agent_work import Work
from .capture import mask_rects
from .hud.platform import capture_exclusion_supported

log = logging.getLogger(__name__)
LIVE = "jester://screen/live"
MOST_LINES = 120            # controls in one answer
MOST_TEXT = 9000            # letters in them
KEEP = 2                    # looks a program can still point at. Each holds a picture
PARTS = {"economy": (1024, 58, 0.5, 4.0), "balanced": (1280, 68, 0.25, 1.5)}      # longest edge, quality, seconds between looks while waiting, and live
BEST = (1568, 75, 0.15, 1.0)
HEAVY = 260_000             # bytes of a picture; above it, it is made smaller


@dataclass
class Refused:
    why: str


EMPTY = Refused("No window of another program is in front now. Jester's own windows are only for the user.")

NOBODY = "the desktop, or Jester's own window, which is painted over"


@dataclass
class View:
    """One look: what its numbers and places mean. In memory only, and gone when the program's access ends."""
    name: str
    seen: Observation                       # the whole screen as Jester read it: only Jester has it
    area: tuple[int, int, int, int] | None  # the part that was given away, in pixels of the screen
    size: tuple[int, int] | None = None     # of the picture that was given away

    def place(self, x: float, y: float) -> dict[str, float]:
        """A place in the picture, as a share of the screen."""
        ax, ay, aw, ah = self.area or (0, 0, self.seen.width, self.seen.height)
        w, h = self.size or (aw, ah)
        return {"x": round((ax + min(x, w - 1) * aw / w) / self.seen.width, 5), "y": round((ay + min(y, h - 1) * ah / h) / self.seen.height, 5)}


@dataclass
class Look:
    """What goes back to the program."""
    payload: dict[str, Any]
    controls: list[str] = field(default_factory=list)
    image: tuple[str, bytes] | None = None
    view: View | None = None
    ok: bool = True

    def hand_over(self, t: Any) -> None:
        t.outcome |= {**self.payload, **({"controls": self.controls} if self.controls else {})}
        t.image = self.image
        if self.view is not None:
            views = t.session.phone_views if t.kind == "phone" else t.session.views
            views[self.view.name] = self.view
            shown = next((k for k, v in reversed(views.items()) if v.size is not None), None)      # its last picture, for places in it
            for old in list(views)[:-KEEP]:
                if old != shown:
                    del views[old]

    def withhold(self, t: Any) -> None:
        t.outcome |= {"screen": "The user kept this view to themselves."}

    def words(self) -> str:
        return "\n".join([str(self.payload.get("app", "")), *self.controls])[:3000]


# ------------------------------------------------------------------------------------------ what may be seen

def left_out(app: str, title: str, cfg: Any) -> bool:
    """Never shown, whatever you share: programs for passwords or money, blocked ones, and those you named."""
    if agent_work.vault(app) or agent_work.own(app):
        return True
    names = [str(n).casefold() for n in (*(cfg.safety.get("blocked_apps") or []), *(cfg.observation.get("never_share") or [])) if str(n).strip()]
    where = f"{app} {title}".casefold()
    return any(n in where for n in names) or bool(title and any(w in title.casefold() for w in spec.load_json("agents.json").get("vault_titles", [])))


def _cut(box: tuple[float, float, float, float], w: int, h: int) -> tuple[int, int, int, int] | None:
    x0, y0, x1, y1 = max(0, round(box[0])), max(0, round(box[1])), min(w, round(box[0] + box[2])), min(h, round(box[1] + box[3]))
    return (x0, y0, x1 - x0, y1 - y0) if x1 - x0 >= 8 and y1 - y0 >= 8 else None


def _inside(e: Element, area: tuple[int, int, int, int]) -> bool:
    x, y = e.center
    return area[0] <= x < area[0] + area[2] and area[1] <= y < area[1] + area[3]


def line(e: Element) -> str:
    """One control, as short as it can be said."""
    what = [f"[{e.id}] {e.role.replace('_', ' ')}"]
    name = " ".join((e.name or e.description or "").split())[:100]
    if name:
        what.append(f"“{name}”")
    value = " ".join(e.for_model().split()) if not e.password else "(hidden)" if e.filled else ""
    if value and value != name:
        what.append(f"= “{value[:300]}”")
    flags = [w for w, on in (("focused", e.focused), ("off", not e.enabled), ("selected", e.selected), ("checked", e.checked is True),
                             ("unchecked", e.checked is False)) if on]
    if e.options:
        what.append("options: " + ", ".join(e.options[:12]))
    return " ".join(what) + (f" ({', '.join(flags)})" if flags else "")


def most(elements: list[Element]) -> list[str]:
    """As many lines as one answer holds, in the order of the screen. Where that isn't all, what can be used comes before mere text:
    the old Windows Calculator has a hundred small texts, and its “=” comes after them."""
    said = [line(e) for e in elements]
    if len(said) <= MOST_LINES and sum(map(len, said)) <= MOST_TEXT:
        return said
    used, kept = 0, []
    for i in sorted(range(len(said)), key=lambda i: not (elements[i].clickable or elements[i].editable or elements[i].role in INTERACTIVE_ROLES)):
        used += len(said[i])
        if len(kept) >= MOST_LINES or used > MOST_TEXT:
            break
        kept.append(i)
    return [said[i] for i in sorted(kept)]


def differs(a: Any, b: Any) -> bool:
    """Is it another picture, apart from a blinking cursor?"""
    if a is None or b is None or a.size != b.size:
        return True
    from PIL import ImageChops
    box = ImageChops.difference(a, b).getbbox()
    if box is None:
        return False
    part = ImageChops.difference(a.crop(box), b.crop(box)).convert("L").histogram()
    return sum(part[25:]) > max(90, a.width * a.height // 20_000)


class Eyes:
    """One for all programs. It makes its own reader of the screen at the first look and lets go of it after the last access has ended."""

    def __init__(self, host: Any) -> None:
        self.host = host
        self.runner = host.runner
        self.one = threading.Lock()         # one look at a time
        self.device: Any = None
        self.count = 0
        self.parts: tuple[int, int, float, float] = self._parts()
        self.listens = False                # a page's console has been asked for
        self.timings: dict[str, float] = {}
        self.follows: dict[Any, Any] = {}   # connections that follow the live view, and what they last heard of
        self.comparing = False
        self.over = False

    def _parts(self) -> tuple[int, int, float, float]:
        """How sharp and how often, by what this computer can do. The same profile as everywhere in Jester."""
        from . import capacity
        try:
            policy = str(self.runner.cfg.browser.get("capacity", "auto"))
            return PARTS.get(capacity.profile(capacity.processor(), capacity.logical_processors(), capacity.memory()[0], policy), BEST)
        except (OSError, ImportError, ValueError, KeyError, AttributeError):
            return PARTS["economy"]

    def _device(self) -> Any:
        if self.device is None:
            from .device import DesktopDevice
            from .page import PageLink
            mine = self.runner.device
            self.device = DesktopDevice(dict(getattr(mine, "cfg", {})), getattr(mine, "link", None), getattr(mine, "injected", None), MOST_LINES + 80,
                                        hands=getattr(mine, "input", None))
            self.device.hears = getattr(mine, "hears", lambda: False)
            self.page = PageLink
        page = getattr(self.runner.device, "page", None)
        self.device.page = None if page is None else self.device.page if self.device.page is not None and self.device.page.link is page.link else self.page(page.link)
        return self.device

    def rest(self) -> None:
        """Nobody has access any more. A look that is running lets go of it when it is done."""
        self.over = True
        if not self.one.acquire(blocking=False):
            return
        try:
            if self.device is not None:
                if self.device.page is not None and self.listens:
                    self.device.page.link.post("errors_off", {})
                self.device.end_task()
            self.device = None
        finally:
            self.one.release()

    # ------------------------------------------------------------ one request

    def do(self, t: Any) -> Look | Refused:
        """In a thread of its own. Nothing here touches Qt or the mouse."""
        try:
            return self._do(t)
        finally:
            if self.over:
                self.rest()

    def _do(self, t: Any) -> Look | Refused:
        ask = t.ask
        if t.kind == "phone":
            from . import agent_phone
            return agent_phone.do(self, t)
        if ask.get("windows"):
            return self.windows(t)
        if ask.get("load"):
            return self.load(t)
        if ask.get("page"):
            return self.page_words(t, ask["page"])
        changed = self._wait(t) if ask.get("until") else None
        if isinstance(changed, Refused):
            return changed
        if t.cancel.is_set():
            return Refused("It was cancelled.")
        got = self.look(t, t.seen)
        if t.outcome.get("ended"):                  # the screen after an action: the action counts, not whether it could be shown
            ok = t.outcome.pop("ended") == "done"
            if isinstance(got, Refused):
                return Look({"screen": got.why}, ok=ok)
            got.ok = ok
        elif isinstance(got, Look) and changed is not None:
            got.payload["happened"] = changed
        return got

    def _front(self, cfg: Any) -> tuple[Any, list[Any]] | Refused:
        """The window the keyboard is in, and every open one, front first."""
        from . import launcher
        windows = launcher._list() or []
        now = launcher.with_keyboard() or launcher.in_front()
        if now is None:
            return Refused("This system doesn't say which window is in front, so only the whole screen can be shared. The user can allow that in Tools → External agents.")
        if not now.app and not now.title:
            return EMPTY
        if not now.id:
            now = next((w for w in windows if w.app == now.app), now)
        if left_out(now.app, now.title, cfg):
            return Refused("The program in front is one the user doesn't share, so nothing of it is shown.")
        if now.id and all(w.id != now.id for w in windows):         # one without a title, which isn't listed: it is in front all the same
            windows = [now, *windows]
        return now, windows

    def look(self, t: Any, ready: Observation | None = None) -> Look | Refused:
        """The screen now, or the one an action has just left (`ready`)."""
        from . import launcher
        session, p, cfg, ask = t.session, t.session.program, self.runner.cfg, t.ask
        whole = p.whole and ask.get("area") == "screen"
        began = time.monotonic()
        with self.one:
            front = self._front(cfg)
            if isinstance(front, Refused) and not (whole and ("which window" in front.why or front is EMPTY)):
                return front
            now, windows = front if not isinstance(front, Refused) else (None, launcher._list() or [])
            device = self._device()
            obs = ready
            if obs is None or obs.image is None:
                obs = device.observe()
                smap = device.map
            else:
                smap = self.runner.device.map
            self.timings = {**getattr(device, "timings", {}), "look_ms": (time.monotonic() - began) * 1000}
            above = now is not None and native.above(now.id)
            if obs.width and (now is None or now.id):
                places = self._places(windows, smap)
            else:
                places = {}
        if left_out(obs.app, obs.window_title, cfg) and not (front is EMPTY and agent_work.own(obs.app)):
            return Refused("The program in front is one the user doesn't share, so nothing of it is shown.")
        if front is EMPTY:          # the desktop, or Jester itself: its windows are painted over below, and what it read there is its own
            obs.elements, obs.app, obs.window_title = [], "", NOBODY
        obs = privacy.clean_screen(obs)
        area: tuple[int, int, int, int] | None = (0, 0, obs.width, obs.height)
        hidden: list[tuple[float, float, float, float]] = [self._own(r, smap) for r in ask.get("own", ())]
        if not whole:
            box = places.get(now.id) if now is not None else None
            area = _cut(box, obs.width, obs.height) if box else None
            for w in windows:                       # what lies over it is another program's
                if now is None or w.id == now.id:
                    break
                if w.id in places and w.app != now.app:
                    hidden.append(places[w.id])
        else:
            hidden += [places[w.id] for w in windows if w.id in places and left_out(w.app, w.title, cfg)]
            if cfg.safety.get("blocked_apps") and not places:
                area = None
        elements = [e for e in obs.elements if area is None or _inside(e, area)]
        return self._tell(t, obs, area, elements, hidden, whole, above)

    @staticmethod
    def _own(rect: tuple[float, float, float, float], smap: Any) -> tuple[float, float, float, float]:
        return tuple(smap.rect_from_input(*rect))  # type: ignore[return-value]

    @staticmethod
    def _places(windows: list[Any], smap: Any) -> dict[int, tuple[float, float, float, float]]:
        from . import launcher
        return {k: smap.rect_from_input(*v) for k, v in launcher.bounds([w.id for w in windows]).items()}

    def _tell(self, t: Any, obs: Observation, area: Any, elements: list[Element], hidden: list[Any], whole: bool, above: bool = False) -> Look | Refused:
        session, cfg, ask = t.session, self.runner.cfg, t.ask
        detail = ask.get("detail", "auto")
        off = cfg.observation.get("send_image", "auto") == "never"
        may = not off and obs.image is not None and area is not None
        if hidden and obs.image is not None:
            obs.image = mask(obs.image, hidden)
            elements = [e for e in elements if not any(x <= e.center[0] < x + w and y <= e.center[1] < y + h for x, y, w, h in hidden)]
            obs.elements = elements
        sparse = not obs.a11y_available or sum(e.clickable or e.editable for e in elements) < 2
        picture = detail in ("image", "both") or "region" in ask or detail == "auto" and (
            sparse or above or whole and "until" not in ask)             # the controls are only those of the window in front, and it asked for all
        if picture and not may:
            if detail != "auto":
                return Refused("Pictures of the screen are off in the user's privacy settings. Ask for detail “elements”." if off else
                               f"There is no picture of the window in front ({obs.app[:80] or 'no name'}): it isn't on the screen, or this system can't show it alone. Ask for detail “elements”.")
            picture = False
        since = session.views.get(ask["since"]) if ask.get("since") else None
        last = next(reversed(session.views.values()), None)
        for old in {id(v): v for v in (since, last) if v is not None and (v is since or t.measures is None and t.kind != "see")}.values():
            if (old.seen.app, old.seen.window_title, [line(e) for e in old.seen.elements]) == (obs.app, obs.window_title, [line(e) for e in obs.elements]) \
                    and old.area == area and (old.size is not None or not picture) and "region" not in ask and not (
                        old.seen.image is not None and obs.image is not None and area is not None and differs(_crop(old.seen.image, area), _crop(obs.image, area))):
                return Look({"view": old.name, "app": obs.app[:80], "unchanged": "It looks as in this view, which you have."})
        self.count += 1
        view = View(f"v{self.count}", obs, area)
        desktop = native.is_desktop(obs.app, obs.window_title)
        out: dict[str, Any] = {"view": view.name, "app": native.called(obs.app, obs.window_title)[:80],
                               "window": "the desktop itself, no window" if desktop else privacy.clean(obs.window_title)[:160]}
        lines: list[str] = []
        if detail in ("auto", "elements", "both"):
            lines = most(elements)
            if len(lines) < len(elements):
                out["more"] = len(elements) - len(lines)
            if sparse and not picture:
                out["note"] = f"This program names {'few of its' if lines else 'no'} controls" + (": detail “image” shows them." if may else ", and a picture isn't possible here.")
        if above:
            out["note"] = f"This program {native.ABOVE} It can't read its controls either. Look at the picture{'' if picture else ': detail “image”'}; jester_window works with it. " + (
                f"jester_load tells you what keeps the computer busy, without this window. {agent_tools.LATE}" if obs.app.casefold() == "taskmgr" else "Steps inside it are the user's.") + (
                f" {native.RAISE}")
        image = None
        if picture:
            began = time.monotonic()
            box = area
            if "region" in ask:
                if last is None or last.size is None or last.area is None:
                    return Refused("A region is a part of a picture: get one first, with detail “image”.")
                x, y, w, h = ask["region"]
                ax, ay, aw, ah = last.area
                kx, ky = aw / last.size[0], ah / last.size[1]
                box = _cut((ax + x * kx, ay + y * ky, w * kx, h * ky), obs.width, obs.height)
                if box is None:
                    return Refused("That region isn't in the picture.")
                view.area = box
            edge, quality = self.parts[:2]
            shot = encode(_crop(obs.image, box), edge, "jpeg", quality)
            while len(shot.data) > HEAVY and quality > 40:
                edge, quality = round(edge * 0.85), quality - 12
                shot = encode(_crop(obs.image, box), edge, "jpeg", quality)
            view.size = (shot.width, shot.height)
            image = (shot.mime, shot.data)
            out["picture"] = {"width": shot.width, "height": shot.height, "shows": "the whole screen" if whole and "region" not in ask else
                              "a part of the window" if "region" in ask else "the window in front"}
            self.timings |= {"encode_ms": (time.monotonic() - began) * 1000, "bytes": float(len(shot.data))}
        return Look(out, lines, image, view)

    # ------------------------------------------------------------ waiting

    def _wait(self, t: Any) -> bool | Refused:
        """Until something happens on the screen, or the time is up. Small looks: only the part that is shared, and no list of controls
        unless a text is waited for."""
        ask, cfg, p = t.ask, self.runner.cfg, t.session.program
        every, end = self.parts[2], time.monotonic() + ask["seconds"]
        want = " ".join(ask.get("text", "").split()).casefold()
        first = next(reversed(t.session.views.values()), None)
        before = None if first is None or first.area is None or first.seen.image is None else (first.area, _crop(first.seen.image, first.area))
        while not t.cancel.is_set():
            began = time.monotonic()
            if want:
                with self.one:
                    front = self._front(cfg)
                    obs = self._device().observe() if not isinstance(front, Refused) else None
                if isinstance(front, Refused):
                    return front
                there = any(want in " ".join(s.split()).casefold() for e in obs.elements if not e.password for s in (e.name, e.value, e.description) if s) \
                    or want in obs.window_title.casefold()
                if there is (ask["until"] == "text"):
                    return True
            else:
                part = self._part(p.whole and ask.get("area") == "screen")
                if isinstance(part, Refused):
                    return part
                if before is None:
                    before = part
                elif before[0] != part[0] or differs(before[1], part[1]):
                    return True
            if time.monotonic() >= end:
                return False
            # A slow computer isn't kept busy: at least as long a pause as the look took.
            t.cancel.wait(min(max(every, time.monotonic() - began), max(0.01, end - time.monotonic())))
        return False

    def _part(self, whole: bool) -> tuple[Any, Any] | Refused:
        """Only the picture of what is shared, for comparing. Nothing is given away."""
        with self.one:
            front = self._front(self.runner.cfg)
            if isinstance(front, Refused) and not whole:
                return front
            device = self._device()
            frame = device._picture()[0]
            if device.link is not None and not capture_exclusion_supported():
                frame.image = mask_rects(frame.image, device.link.mask_rects_px(frame.map))     # Jester's own bar moves while it works
            if whole:
                return (0, 0, frame.image.width, frame.image.height), frame.image
            now, _ = front  # type: ignore[misc]
            box = self._places([now], frame.map).get(now.id)
        area = _cut(box, frame.image.width, frame.image.height) if box else (0, 0, frame.image.width, frame.image.height)
        if area is None:
            return Refused("The window in front isn't on this screen.")
        return area, _crop(frame.image, area)

    def moved(self) -> list[Any]:
        """Whose live view shows something else than when they last heard of it."""
        out = []
        parts: dict[bool, Any] = {}
        for s in list(self.follows):
            whole = s.program.whole
            if whole not in parts:
                parts[whole] = self._part(whole)
            now, before = parts[whole], self.follows.get(s)
            if isinstance(now, Refused):
                continue
            if before is None or before[0] != now[0] or differs(before[1], now[1]):
                self.follows[s] = now
                if before is not None:
                    out.append(s)
        return out

    # ------------------------------------------------------------ lists and pages

    def windows(self, t: Any) -> Look | Refused:
        from . import launcher
        found = launcher._list()
        if found is None:
            return Refused("This system doesn't tell which windows are open.")
        cfg, whole = self.runner.cfg, t.session.program.whole
        seen = [w for w in found if not left_out(w.app, w.title, cfg)]
        # Titles are names of documents and pages: of the other windows only if you share the whole screen.
        seen = [w for w in seen if not native.is_desktop(w.app, w.title)]
        return Look({"windows": [{"app": native.called(w.app, w.title)[:60], **({"title": privacy.clean(w.title)[:120]} if whole or i == 0 else {})}
                                 for i, w in enumerate(seen[:40])]})

    def load(self, t: Any) -> Look | Refused:
        from . import load
        cfg = self.runner.cfg
        try:
            got = load.read(lambda name: left_out(name, "", cfg) and not agent_work.own(name), t.cancel.is_set)      # Jester's own share isn't a secret
        except (OSError, ValueError) as e:
            log.info("couldn't read what keeps the computer busy: %s", type(e).__name__)
            return Refused("This computer doesn't tell what keeps it busy.")
        return Look(got) if got is not None else Refused("It was cancelled.")

    def page_words(self, t: Any, what: str) -> Look | Refused:
        page = getattr(self.runner.device, "page", None)
        if page is None or not page.link.connected:
            return Refused("No browser with Jester's extension is connected. The user can set it up under Tools → Browser. jester_observe works without it.")
        from jester_core.tools import ToolError
        cfg, p = self.runner.cfg, t.session.program
        if what != "tabs":
            front = self._front(cfg)
            if isinstance(front, Refused):
                return front
        if what == "errors" and not p.console:
            return Refused("The user hasn't allowed this program to read the browser's console. They can in Tools → External agents.")
        if what == "tabs" and not p.whole:
            return Refused("Only the window in front is shared, so the other tabs aren't named.")
        try:
            self.listens = self.listens or what == "errors"
            pending = page.link.post({"snapshot": "outline", "text": "text", "tabs": "tabs", "errors": "errors"}[what], {})
            got = pending.result(6.0) if pending is not None else None
        except TimeoutError:
            return Refused("The browser didn't answer. Try jester_observe.")
        except ToolError as e:
            return Refused(f"The browser said: {e}"[:300])
        if got is None:
            return Refused("The browser isn't there any more.")
        if what == "tabs":
            rows = [f"{'* ' if r.get('active') else ''}{str(r.get('title'))[:100]} — {str(r.get('url'))[:200]}" for r in got if not left_out(
                "browser", f"{r.get('title')} {r.get('url')}", cfg)]
            return Look({"tabs": [privacy.clean(r) for r in rows[:60]]})
        url, title = str(got.get("url") or ""), str(got.get("title") or "")
        if left_out("browser", f"{title} {url}", cfg):
            return Refused("This page is one the user doesn't share.")
        out = {"url": url[:400], "title": privacy.clean(title)[:200]}
        if what == "errors":
            return Look({**out, "since": "the page began to load" if got.get("since") == "load" else "this was first asked here. Reload the page to hear of errors while it loads", "errors": [privacy.clean(str(x))[:500] for x in (got.get("errors") or [])[:50]]})
        words = privacy.clean(str(got.get("text") or ""))
        return Look({**out, "text": words[:20_000], **({"cut": True} if len(words) > 20_000 or got.get("cut") else {})})


def _crop(image: Any, area: tuple[int, int, int, int]) -> Any:
    x, y, w, h = area
    return image if (x, y) == (0, 0) and (w, h) == image.size else image.crop((x, y, x + w, y + h))


# ------------------------------------------------------------------------------------------ the tools, as requests

def request(session: Any, name: str, args: dict[str, Any], epoch: int, Ticket: Any) -> Any:
    """A Ticket, or what to answer when there can't be one. ValueError: it makes no sense."""
    p, share = session.program, session.host.shares(session.program)
    after = {"detail": "auto", "area": "screen" if p.whole else "window"}
    if name == "jester_act":
        steps = args.get("steps")
        view = session.view(args.get("view"), spots=isinstance(steps, list) and any(isinstance(s, dict) and "x" in s for s in steps)
                            and not any(isinstance(s, dict) and "element" in s for s in steps))
        t = Ticket(session, "work", agent_tools.act(args, view), epoch)
        observe = args.get("observe", "auto" if share in ("after", "live") else "none")
        if observe != "none":
            t.ask = {**after, "area": "window", "detail": observe}
        return t
    if name in agent_tools.PHONE:
        from . import agent_phone
        return agent_phone.request(session, name, args, epoch, Ticket)
    if name == "jester_observe":
        ask = agent_tools.look(args, p.whole)
        t = Ticket(session, "see", Work("Look at the screen", lane="eyes"), epoch)
    elif name == "jester_wait":
        if set(args) - {"until", "text", "seconds", "detail"} or args.get("until") not in ("change", "text", "gone") or args.get("detail", "auto") not in agent_tools.DETAILS \
                or (args["until"] == "change") == ("text" in args):
            raise ValueError("Say until change, or until text or gone with the text.")
        ask = {**after, "detail": args.get("detail", "auto"), "until": args["until"],
               "seconds": agent_tools._number(args.get("seconds", 5), agent_tools.MAX_WAIT_S, 0.1),
               **({"text": agent_work._name(args["text"], 200)} if "text" in args else {})}
        t = Ticket(session, "see", Work("Wait for the screen", lane="eyes"), epoch)
    elif name in ("jester_windows", "jester_load"):
        if args:
            raise ValueError
        ask, words = ({"windows": True}, "List the windows") if name == "jester_windows" else ({"load": True}, "See what keeps the computer busy")
        t = Ticket(session, "see", Work(words, lane="eyes"), epoch)
    else:
        if set(args) != {"what"} or args["what"] not in ("snapshot", "text", "tabs", "errors"):
            raise ValueError("Say what: snapshot, text, tabs or errors.")
        ask, t = {"page": args["what"]}, Ticket(session, "see", Work("Read the page", lane="eyes"), epoch)
    t.ask = ask
    return t


# ------------------------------------------------------------------------------------------ the live view

def resource(host: Any, session: Any, msg: dict[str, Any], method: str, params: dict[str, Any]) -> dict[str, Any] | None:
    """MCP's way to follow something: a program that can, subscribes, hears that it changed, and reads it when it wants to."""
    reply = {"jsonrpc": "2.0", "id": msg["id"]}
    p = session.program
    live = host.on(p) and host.shares(p) == "live" and p.run != "agent"
    if method == "resources/list":
        return {**reply, "result": {"resources": [{"uri": LIVE, "name": "screen", "title": "The user's screen, live", "mimeType": "image/jpeg",
                                                   "description": "What the user shares of the screen now. Subscribe to hear when it changes."}] if live else []}}
    if method == "resources/templates/list":
        return {**reply, "result": {"resourceTemplates": []}}
    if params.get("uri") != LIVE or not live:
        return {**reply, "error": {"code": -32002, "message": "The user doesn't share a live view with this program now."}}
    if method in ("resources/subscribe", "resources/unsubscribe"):
        session.watching = method == "resources/subscribe"
        host.follow(session)
        return {**reply, "result": {}}
    if method == "resources/read":
        host.read_live(session, msg["id"])
        return None
    return {**reply, "error": {"code": -32601, "message": "Method unavailable"}}


def contents(said: dict[str, Any], image: tuple[str, bytes] | None) -> dict[str, Any]:
    out: list[dict[str, Any]] = [{"uri": LIVE, "mimeType": "application/json", "text": json.dumps(said, ensure_ascii=False)}]
    if image:
        out.append({"uri": LIVE, "mimeType": image[0], "blob": base64.b64encode(image[1]).decode("ascii")})
    return {"contents": out}

"""One locally reviewed external observation, no retained screen history."""
from __future__ import annotations

import io
import json

from jester_core import privacy
from jester_core.datatypes import Observation


def permitted(cfg, picture):
    # A desktop picture can include several applications. A window title alone cannot
    # rule out blocked sites in other windows, so refuse any configured deny-list.
    return (cfg.mode == "act" and not cfg.safety.get("blocked_apps")
            and (cfg.observation.get("send_image", "auto") != "never" if picture
                 else bool(cfg.desktop.get("accessibility", True))))


def prepare(obs, picture):
    from jester_core.log import mask

    obs = privacy.clean_screen(obs)
    if picture:
        # Do not expose any text-entry values, even in non-password boxes.
        boxes = [e.bounds for e in obs.elements if e.editable or e.password]
        im = mask(obs.image, boxes) if boxes else obs.image.copy()
        im.thumbnail((640, 360))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "PNG")
        return {}, buf.getvalue()
    controls = [{"role": e.role, "name": e.name[:80], "enabled": e.enabled} for e in obs.elements
                if not e.password and not e.editable and e.role in
                ("button", "checkbox", "radio", "switch", "tab", "menu_item", "combo_box", "link")]
    # Keep the exact data small enough to review in the local prompt.
    data = {"app": privacy.clean(obs.app)[:80], "controls": []}
    for control in controls:
        if len(json.dumps([data, control], ensure_ascii=False)) > 900:
            break
        data["controls"].append(control)
    return data, None


def capture(cfg, picture):
    from . import a11y, launcher
    from .capture import Capturer, ScreenMap

    if not permitted(cfg, picture):
        return None
    window = launcher.in_front()
    if not window or not window.id:
        return None
    grabber = Capturer(cfg.desktop.get("monitor", "active"))
    mon = grabber.lock()
    try:
        if picture:
            frame = grabber.grab()
            mapping, image = frame.map, frame.image
        else:
            mapping, image = ScreenMap(mon, mon.width, mon.height), None
        snap = a11y.backend().snapshot() if cfg.desktop.get("accessibility", True) else None
        if launcher.in_front() != window or (not picture and not snap):
            return None
        elements = a11y.to_elements(snap, mapping, 500) if snap else []
        obs = Observation("desktop", mapping.img_w, mapping.img_h, elements, app=window.app, image=image)
        return prepare(obs, picture)
    finally:
        grabber.unlock()

"""The agent loop: observe → decide → gate → act → verify, until done, stopped or out of budget.

Platform code supplies a Device (screen + input) and an Interaction (HUD, approvals, questions). The loop
itself has no GUI and no OS code, so it runs the same on desktop, over ADB, and in tests (sim.SimDevice).
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from . import fastpath, prompts, spec
from .config import Config
from .datatypes import ActionResult, Element, Observation
from .grounding.coords import to_pixels
from .grounding.parse import ParseError, normalise, parse_action
from .log import StepLogger, new_task_id
from .observe.frames import FrameGate, encode, hamming
from .providers.base import Image, Message
from .providers.router import AllProvidersFailed, Cancelled, Router
from .safety import injection
from .safety.gate import RiskGate
from .safety.limits import Limits
from .usage import UsageTracker

log = logging.getLogger("jester.loop")

Point = tuple[int, int]


# --------------------------------------------------------------------------- interfaces

class Device(Protocol):
    platform: str

    def observe(self) -> Observation:
        """Current screen: size, accessibility elements (ids assigned by the device) and a PIL image."""

    def perform(self, action: dict[str, Any], points: dict[str, Point]) -> ActionResult:
        """Run one normalised action. points holds screen pixels for "target", "from" and "to" when present."""


class Interaction(Protocol):
    def hud(self, state: dict[str, Any]) -> None: ...

    def approve(self, prompt: str, category: str, timeout_s: float, control: "AgentControl") -> bool:
        """Physical confirmation only (click/tap on the HUD or a key). Default on timeout: False."""

    def handoff(self, prompt: str, control: "AgentControl") -> bool:
        """The user does a step themselves (credentials, takeover). True = resume, False = stop."""

    def ask(self, question: str, control: "AgentControl") -> str | None:
        """Ask the user a question. None = no answer (stop)."""

    def point(self, point: Point, label: str, shape: str, control: "AgentControl") -> bool:
        """Show the user where to act (point mode). Returns when they continue; False = stop."""


class NullInteraction:
    """Headless default: denies approvals, stops on handoffs and questions. Safe for scripts and tests."""

    def __init__(self) -> None:
        self.states: list[dict[str, Any]] = []

    def hud(self, state: dict[str, Any]) -> None:
        self.states.append(state)

    def approve(self, prompt: str, category: str, timeout_s: float, control: "AgentControl") -> bool:
        return False

    def handoff(self, prompt: str, control: "AgentControl") -> bool:
        return False

    def ask(self, question: str, control: "AgentControl") -> str | None:
        return None

    def point(self, point: Point, label: str, shape: str, control: "AgentControl") -> bool:
        return True


class AgentControl:
    """Thread-safe controls the UI uses while a task runs: stop, pause/resume, steering notes."""

    def __init__(self) -> None:
        self.stop_event = threading.Event()
        self._paused = threading.Event()
        self.pause_reason = ""
        self._steering: queue.Queue[str] = queue.Queue()

    def stop(self) -> None:
        self.stop_event.set()
        self._paused.clear()

    def pause(self, reason: str = "Paused") -> None:
        self.pause_reason = reason
        self._paused.set()

    def user_activity(self) -> None:
        """Called by the device when the user moves the mouse / touches the screen: the agent yields at once."""
        self.pause("You took over")

    def resume(self) -> None:
        self._paused.clear()

    @property
    def stopped(self) -> bool:
        return self.stop_event.is_set()

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def steer(self, note: str) -> None:
        if note.strip():
            self._steering.put(note.strip())

    def take_steering(self) -> list[str]:
        out = []
        while True:
            try:
                out.append(self._steering.get_nowait())
            except queue.Empty:
                return out

    def sleep(self, seconds: float) -> bool:
        """Interruptible sleep. False if stopped."""
        return not self.stop_event.wait(seconds)


@dataclass
class TaskResult:
    task_id: str
    status: str  # done | failed | stopped | cancelled | limit | error
    summary: str
    success: bool
    steps: int
    usage: UsageTracker
    log_dir: str = ""
    history: list[prompts.Step] = field(default_factory=list)


# --------------------------------------------------------------------------- helpers

def _sig(obs: Observation) -> tuple:
    return tuple((e.role, e.label(), e.value, e.focused, e.checked, tuple(round(b) for b in e.bounds))
                 for e in obs.elements)


def _changed(before: Observation, after: Observation, threshold: int) -> bool:
    if before.frame_hash and after.frame_hash and hamming(before.frame_hash, after.frame_hash) > threshold:
        return True
    return _sig(before) != _sig(after) or before.app != after.app


def resolve(target: dict[str, Any], obs: Observation) -> Point:
    if "element" in target:
        el = obs.element(int(target["element"]))
        if el is None:
            raise LookupError(f"there is no element [{target['element']}] on screen")
        if not el.enabled:
            log.debug("element %s is disabled", el.id)
        cx, cy = el.center
        return int(round(cx)), int(round(cy))
    return to_pixels(float(target["x"]), float(target["y"]), (obs.width, obs.height))


def _status_text(action: dict[str, Any]) -> str:
    reason = (action.get("reason") or "").strip()
    if reason:
        return reason[:60]
    return action["action"].replace("_", " ").capitalize()


# --------------------------------------------------------------------------- the agent

class Agent:
    def __init__(self, cfg: Config, device: Device, interaction: Interaction | None = None,
                 router: Router | None = None, *, control: AgentControl | None = None,
                 clock: Callable[[], float] = time.monotonic, settle_s: float = 0.4) -> None:
        self.cfg = cfg
        self.device = device
        self.ui = interaction or NullInteraction()
        self.usage = router.usage if router else UsageTracker()
        self.router = router or Router(cfg, self.usage)
        self.control = control or AgentControl()
        self.clock = clock
        self.settle_s = settle_s
        self.gate = RiskGate(cfg.safety.get("extra_risk_words") or None)
        obs_cfg = cfg.observation
        self.frames = FrameGate(int(obs_cfg.get("change_threshold", 6)))
        self.platform = device.platform
        self._hud_steps: list[dict[str, str]] = []
        self._task = ""
        self._model = ""

    # ---------------------------------------------------------------- HUD

    def _hud(self, state: str, text: str = "", **extra: Any) -> None:
        doc: dict[str, Any] = {"state": state, "text": text[:200], "task": self._task,
                               "steps": self._hud_steps[-5:], "model": self._model,
                               "tokens": self.usage.tokens, "cost_usd": round(self.usage.cost_usd, 6)}
        doc.update(extra)
        if "buttons" not in doc:
            doc["buttons"] = ["stop"] if state not in ("done", "error", "hidden") else []
        try:
            self.ui.hud(doc)
        except Exception:  # a broken HUD must never break the task
            log.exception("HUD update failed")

    def _hud_step(self, text: str, status: str) -> None:
        if self._hud_steps and self._hud_steps[-1]["status"] == "running":
            self._hud_steps[-1]["status"] = status if status != "running" else "done"
        if status == "running":
            self._hud_steps.append({"text": text[:60], "status": "running"})
        self._hud_steps = self._hud_steps[-5:]

    # ---------------------------------------------------------------- run

    def run(self, task: str, *, mode: str | None = None, task_id: str | None = None) -> TaskResult:
        mode = mode or self.cfg.mode
        task_id = task_id or new_task_id()
        self._task = task
        lcfg = self.cfg.log
        logger = StepLogger(task_id, lcfg.get("dir") or None, bool(lcfg.get("screenshots", True)),
                            bool(lcfg.get("enabled", True)))
        limits = Limits.from_config(self.cfg.limits, self.clock)
        history: list[prompts.Step] = []
        plan = ""
        steering: list[str] = []
        failures = 0
        step = 0
        prev_obs: Observation | None = None
        pending_verify: tuple[int, dict[str, Any]] | None = None
        last_image_size: tuple[int, int] | None = None
        last_sent_sig: tuple | None = None
        force_image = True
        self.frames.reset()

        logger.write(0, "task_start", message=task, action={"mode": mode, "platform": self.platform})
        self._hud("thinking", "Starting…")

        def finish(status: str, summary: str, success: bool) -> TaskResult:
            self._hud_step("", "done" if success else "failed")
            logger.write(step, "task_end", message=summary,
                         result={"ok": success}, action={"status": status, "usage": self.usage.summary()})
            logger.close()
            if status == "done" and success:
                self._hud("done", summary or "Done", auto_hide_ms=3000)
            elif status == "stopped":
                self._hud("hidden", "Stopped")
            else:
                self._hud("error", summary, buttons=["retry"])
            return TaskResult(task_id, status, summary, success, step, self.usage,
                              str(logger.dir) if logger.enabled else "", history)

        queued = fastpath.match(task, self.platform) if mode == "act" else None

        try:
            while True:
                # ---- stop / pause / limits
                if self.control.stopped:
                    return finish("stopped", "Stopped by you", False)
                if self.control.paused:
                    self._hud("paused", self.control.pause_reason, buttons=["resume", "stop"])
                    logger.write(step, "user", message=f"paused: {self.control.pause_reason}")
                    while self.control.paused and not self.control.stopped:
                        self.control.sleep(0.1)
                    if self.control.stopped:
                        continue
                    force_image = True
                    history.append(prompts.Step({"action": "wait", "reason": "user took over"},
                                                "the user used the device; re-check the screen"))
                why = limits.exceeded(step, self.usage, failures)
                if why:
                    return finish("limit", f"Stopped: {why}", False)
                step += 1
                steering += self.control.take_steering()

                # ---- observe
                obs = self.device.observe()
                send_image = False
                if obs.image is not None:
                    changed, h = self.frames.check(obs.image)
                    # Small changes (a dialog's text, a new list) can slip under the image hash; the tree catches them.
                    if not changed and last_sent_sig is not None:
                        changed = last_sent_sig != (obs.app, _sig(obs))
                    obs.frame_hash, obs.changed = h, changed
                if pending_verify and prev_obs is not None:
                    vstep, vaction = pending_verify
                    moved = _changed(prev_obs, obs, self.frames.threshold)
                    if moved:
                        failures = 0  # a step that visibly worked ends the failure streak
                    else:
                        history[-1].outcome = "no visible change"
                        failures += 1  # same frame as before: no need to resend the image
                    logger.write(vstep, "verify", result={"ok": moved, "changed": moved})
                    pending_verify = None
                for el, marker in injection.scan(obs):
                    logger.write(step, "observe", message=f"possible injection in [{el.id}]: {marker!r}")
                shot = logger.screenshot(step, obs.image)
                logger.write(step, "observe", screenshot=shot,
                             message=f"{len(obs.elements)} elements, app={obs.app or '?'}")
                prev_obs = obs

                # ---- decide
                if queued:
                    raw_action = queued.pop(0)
                    try:
                        action = normalise(raw_action, platform=self.platform)
                    except ParseError as e:
                        queued = None
                        history.append(prompts.Step(raw_action, f"invalid: {e}"))
                        continue
                    self._model = "local fast path"
                    logger.write(step, "model", message="fast path", action=action)
                else:
                    info = self.router.first_available("actor")
                    if info is None:
                        return finish("error", "No model available. Run `jester doctor`.", False)
                    if step == 1 and self.cfg.chain("planner") and not plan:
                        plan = self._plan(task, obs, history, steering)
                    mode_image = self.cfg.observation.get("send_image", "auto")
                    want = mode_image == "always" or (mode_image == "auto" and (
                        force_image or obs.changed or not obs.elements or not obs.a11y_available))
                    send_image = bool(info.vision and obs.image is not None and want and mode_image != "never")
                    ctx = prompts.PromptContext(task, self.platform, obs, history, plan, steering, mode,
                                                send_image, int(self.cfg.observation.get("max_elements", 150)))
                    images: list[Image] = []
                    if send_image:
                        edge = int(info.max_image_edge or self.cfg.observation.get("max_edge", 1280))
                        frame = encode(obs.image, edge, self.cfg.observation.get("format", "jpeg"),
                                       int(self.cfg.observation.get("quality", 70)))
                        images = [Image(frame.b64, frame.mime, frame.width, frame.height)]
                        last_image_size = (frame.width, frame.height)
                        self.frames.mark_sent(obs.frame_hash)
                        last_sent_sig = (obs.app, _sig(obs))
                        force_image = False
                    messages = self._messages(info.prompt_style, ctx, images)
                    self._model = info.ref
                    self._hud("thinking", "Thinking…")
                    try:
                        routed = self.router.complete("actor", messages, max_tokens=700,
                                                      json_mode=info.prompt_style == "json",
                                                      cancel=self.control.stop_event)
                    except Cancelled:
                        continue
                    except AllProvidersFailed as e:
                        logger.write(step, "error", message=str(e))
                        return finish("error", "All models failed: " + str(e)[:150], False)
                    resp, info = routed.response, routed.info
                    self._model = info.ref
                    logger.write(step, "model", model={
                        "provider": resp.provider, "model": resp.model, "tokens_in": resp.usage.tokens_in,
                        "tokens_out": resp.usage.tokens_out, "cost_usd": routed.cost_usd,
                        "latency_ms": round(resp.latency_ms, 1)}, message=resp.text[:2000])
                    size = last_image_size or (obs.width, obs.height)
                    try:
                        action = parse_action(resp.text, platform=self.platform, prompt_style=info.prompt_style,
                                              convention=info.coords, image_size=size)
                    except ParseError as e:
                        failures += 1
                        history.append(prompts.Step({"action": "invalid"}, f"your reply was invalid: {e}"[:300]))
                        logger.write(step, "error", message=f"parse: {e}")
                        continue
                    if steering:
                        # Steering notes stay in the prompt until the model has acted on them once.
                        steering = []

                name = action["action"]
                kind = spec.actions()[name]["kind"]
                logger.write(step, "action", action=action)

                # ---- point mode never acts
                if mode == "point" and kind == "act":
                    failures += 1
                    history.append(prompts.Step(action, "not allowed in point mode: use point"))
                    continue

                # ---- control actions
                if name == "done":
                    return finish("done" if action.get("success", True) else "failed",
                                  action.get("summary", ""), bool(action.get("success", True)))
                if name == "ask_user":
                    res = self._ask_user(action, logger, step)
                    if res is None:
                        return finish("stopped", "Stopped: waiting for you", False)
                    history.append(prompts.Step(action, res))
                    force_image = True
                    continue
                if name == "wait":
                    self._hud_step(_status_text(action), "running")
                    self._hud("acting", _status_text(action))
                    self.control.sleep(action.get("ms", 1000) / 1000)
                    history.append(prompts.Step(action, "waited"))
                    continue

                # ---- gate
                decision = self.gate.evaluate(action, obs)
                approved: bool | None = None
                if decision.decision == "handoff":
                    self._hud("paused", decision.prompt, buttons=["resume", "stop"])
                    ok = self.ui.handoff(decision.prompt, self.control)
                    logger.write(step, "gate", gate={"decision": "handoff", "category": decision.category,
                                                     "reason": decision.reason, "approved": ok})
                    if not ok:
                        return finish("stopped", "Stopped: this step needs you", False)
                    history.append(prompts.Step(action, "the user did this step themselves"))
                    force_image = True
                    continue
                if decision.decision == "approve":
                    timeout = float(self.cfg.safety.get("approval_timeout_s", 5))
                    self._hud("approval", decision.prompt, buttons=["approve", "cancel"],
                              approval={"prompt": decision.prompt, "category": decision.category,
                                        "timeout_ms": max(1000, int(timeout * 1000))})
                    approved = bool(self.ui.approve(decision.prompt, decision.category, timeout, self.control))
                    logger.write(step, "gate", gate={"decision": "approve", "category": decision.category,
                                                     "reason": decision.reason, "approved": approved})
                    if not approved:
                        return finish("cancelled", f"Cancelled: you did not approve “{decision.prompt}”", False)

                # ---- act / point
                try:
                    points = {k: resolve(action[k], obs) for k in ("target", "from", "to") if k in action}
                except LookupError as e:
                    failures += 1
                    history.append(prompts.Step(action, f"failed: {e}"))
                    continue
                text = _status_text(action)
                if name == "point":
                    p = points["target"]
                    self._hud("pointing", action.get("label", text),
                              point={"x": p[0], "y": p[1], "label": action.get("label", ""),
                                     "shape": action.get("shape", "circle")})
                    if not self.ui.point(p, action.get("label", ""), action.get("shape", "circle"), self.control):
                        return finish("stopped", "Stopped", False)
                    history.append(prompts.Step(action, "shown to the user"))
                    force_image = True
                    continue

                self._hud_step(text, "running")
                cursor = {"x": points["target"][0], "y": points["target"][1], "click": True} if "target" in points else None
                self._hud("acting", text, **({"cursor": cursor} if cursor else {}))
                if self.control.stopped or self.control.paused:
                    continue  # never act after a stop/takeover that arrived while we were deciding
                t0 = time.monotonic()
                try:
                    result = self.device.perform(action, points)
                except Exception as e:  # device errors become failed steps, not crashes
                    log.exception("perform failed")
                    result = ActionResult(False, str(e)[:200])
                logger.write(step, "action", action=action, result={"ok": result.ok, "error": result.error},
                             duration_ms=round((time.monotonic() - t0) * 1000, 1))
                if not result.ok:
                    failures += 1
                    self._hud_step(text, "failed")
                    history.append(prompts.Step(action, f"failed: {result.error}"))
                    force_image = True
                    continue
                history.append(prompts.Step(action, "ok"))
                if spec.actions()[name].get("expects_change"):
                    pending_verify = (step, action)
                else:
                    failures = 0
                self.control.sleep(self.settle_s)
        except Exception as e:
            log.exception("task crashed")
            logger.write(step, "error", message=f"{type(e).__name__}: {e}")
            return finish("error", f"Internal error: {e}", False)

    # ---------------------------------------------------------------- pieces

    def _messages(self, style: str, ctx: prompts.PromptContext, images: list[Image]) -> list[Message]:
        if style == "uitars":
            return [Message("system", prompts.uitars_prompt(ctx)),
                    Message("user", "Current screenshot:" if images else "(screen unchanged)", images)]
        if style == "autoglm":
            return [Message("user", prompts.autoglm_prompt(ctx), images)]
        return [Message("system", prompts.system_prompt(ctx)), Message("user", prompts.actor_prompt(ctx), images)]

    def _plan(self, task: str, obs: Observation, history: list[prompts.Step], steering: list[str]) -> str:
        ctx = prompts.PromptContext(task, self.platform, obs, history, "", steering)
        try:
            routed = self.router.complete("planner", [Message("user", prompts.planner_prompt(ctx))],
                                          max_tokens=400, cancel=self.control.stop_event)
        except (AllProvidersFailed, Cancelled) as e:
            log.info("planner unavailable: %s", e)
            return ""
        return routed.response.text.strip()[:1500]

    def _ask_user(self, action: dict[str, Any], logger: StepLogger, step: int) -> str | None:
        kind = action.get("kind", "question")
        q = action.get("question", "")
        if kind in ("credential", "takeover"):
            prompt = q or "Please do this step yourself, then press Resume."
            self._hud("paused", prompt, buttons=["resume", "stop"])
            ok = self.ui.handoff(prompt, self.control)
            logger.write(step, "user", message=f"handoff ({kind}): {'resumed' if ok else 'stopped'}")
            return "the user did this step themselves" if ok else None
        self._hud("paused", q, buttons=["stop"])
        answer = self.ui.ask(q, self.control)
        logger.write(step, "user", message=f"asked: {q}")
        if answer is None:
            return None
        return f"the user answered: {answer}"

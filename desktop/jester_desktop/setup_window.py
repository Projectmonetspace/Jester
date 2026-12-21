"""The setup window: paste a key, and Jester loads the models and suggests one.

With an OpenRouter key it checks the key, loads OpenRouter's live model list, and shows the recommended
model (the default profile's), the cheapest, the smartest and a free one. It then times a tiny request to
each on your key to find the fastest. Jester picks the recommended model for you (the free one if the
account has no credits); choose another and press "Use this model" to switch. A Gemini key works too
(free tier). Keys go to the OS keychain. Without one, a key is kept only until Jester closes, unless you
choose to save it in a private file.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import httpx
from jester_core import config as jconfig
from jester_core import onboard, picks, voice
from jester_core.secrets import get_secret, redact
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .hud.theme import BALLS, STATE_COLORS

GEMINI_MODELS = "https://generativelanguage.googleapis.com/v1beta/models"

# The mode picker: one line per catalogue profile. Profiles not listed here show the catalogue's description.
MODES = {
    "instant": "Instant (default): a cheap decision model picks each click, DeepSeek plans. Fastest, cheapest.",
    "fast-cheap": "Fast-cheap: the model below does every step. A little slower, about the same cost.",
    "instant-free": "Instant free: free models only, rate-limited. For trying it out.",
    "max-quality": "Max quality: Gemini 3.8 Flash plans. About 10x the cost.",
    "local-free": "Local: Ollama on this computer only, $0. Needs a strong PC.",
}
# Profiles whose own models replace the one chosen below (a paid pick would defeat a free or local profile).
OWN_MODELS = {"instant-free", "local-free", "max-quality"}

STYLE = """
QDialog { background: #12121A; }
QLabel { color: #E8E8EE; font-size: 13px; }
QLabel#title { font-size: 20px; font-weight: 600; }
QLabel#dim { color: #A3A3B2; font-size: 12px; }
QLabel#status { color: #E8E8EE; font-size: 13px; padding: 8px 10px; background: rgba(255,255,255,0.05);
                border-radius: 10px; }
QLineEdit { background: rgba(255,255,255,0.07); color: #F4F4F6; border: 1px solid rgba(255,255,255,0.16);
            border-radius: 10px; padding: 8px 10px; font-size: 13px; selection-background-color: #A78BFA; }
QLineEdit:focus { border-color: #A78BFA; }
QListWidget { background: rgba(255,255,255,0.04); color: #F4F4F6; border: 1px solid rgba(255,255,255,0.10);
              border-radius: 12px; padding: 4px; font-size: 13px; outline: 0; }
QListWidget::item { padding: 9px 10px; border-radius: 8px; margin: 2px; }
QListWidget::item:selected { background: rgba(167,139,250,0.28); color: #FFFFFF; }
QListWidget::item:hover:!selected { background: rgba(255,255,255,0.06); }
QPushButton { background: rgba(255,255,255,0.09); color: #F4F4F6; border: 0; border-radius: 10px;
              padding: 8px 14px; font-size: 13px; }
QPushButton:hover { background: rgba(255,255,255,0.16); }
QPushButton:disabled { color: #6B6B78; }
QPushButton#primary { background: #7C5CF0; color: white; font-weight: 600; }
QPushButton#primary:hover { background: #8D70F5; }
QPushButton#primary:disabled { background: rgba(124,92,240,0.35); }
QCheckBox { color: #A3A3B2; font-size: 12px; }
QComboBox { background: rgba(255,255,255,0.07); color: #F4F4F6; border: 1px solid rgba(255,255,255,0.16);
            border-radius: 10px; padding: 7px 10px; font-size: 13px; }
QComboBox:focus { border-color: #A78BFA; }
QComboBox::drop-down { border: 0; width: 24px; }
QComboBox QAbstractItemView { background: #1C1C26; color: #F4F4F6; border: 1px solid rgba(255,255,255,0.16);
                              selection-background-color: rgba(167,139,250,0.35); outline: 0; padding: 4px; }
"""


class _Signals(QObject):
    status = Signal(str, str)              # text, tone (info | ok | warn | error)
    models = Signal(object, object, bool)  # suggestions, models, has_credits
    timed = Signal(object)                 # {id: seconds | None}
    busy = Signal(bool)
    reload = Signal(object)                # config path to reload on the UI thread


class SetupWindow(QDialog):
    def __init__(self, cfg: jconfig.Config | None = None, on_saved: Callable[[], None] | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Jester setup")
        self.setStyleSheet(STYLE)
        self.setMinimumSize(640, 680)
        self.resize(680, 720)
        self.cfg = cfg or jconfig.load()
        self.on_saved = on_saved
        self.models: list[dict[str, Any]] = []
        self.suggestions: list[dict[str, Any]] = []
        self.latency: dict[str, float | None] = {}
        self.has_credits = True
        self.key = ""
        self._pending_file_key: tuple[str, str] | None = None  # a key kept for this session only (no keychain)
        self.sig = _Signals()
        self.sig.status.connect(self._set_status)
        self.sig.models.connect(self._got_models)
        self.sig.timed.connect(self._got_times)
        self.sig.busy.connect(self._set_busy)
        self.sig.reload.connect(self._reload)

        dots = "".join(f'<span style="color:{c}">●</span>' for c in BALLS)
        title = QLabel(f"{dots}&nbsp; Set up Jester")
        title.setObjectName("title")
        intro = QLabel("Paste an API key. Jester then loads the models and picks one for you. "
                       '<a style="color:#C4B5FD" href="https://openrouter.ai/keys">Get an OpenRouter key</a> '
                       '(every model, pay per use) or a <a style="color:#C4B5FD" '
                       'href="https://aistudio.google.com/apikey">Gemini key</a> (free tier).')
        intro.setWordWrap(True)
        intro.setOpenExternalLinks(True)
        intro.setTextFormat(Qt.TextFormat.RichText)

        self.field = QLineEdit()
        self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.field.setPlaceholderText("sk-or-v1-…  or  AIza…")
        self.field.returnPressed.connect(self.save_key)
        show = QCheckBox("Show")
        show.toggled.connect(lambda on: self.field.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        self.save_btn = QPushButton("Save key")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self.save_key)
        row = QHBoxLayout()
        row.addWidget(self.field, 1)
        row.addWidget(show)
        row.addWidget(self.save_btn)

        self.status = QLabel("")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.status.setOpenExternalLinks(False)
        self.status.linkActivated.connect(self._link)
        self.status.hide()

        self.list = QListWidget()
        self.list.setMinimumHeight(260)
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemDoubleClicked.connect(lambda _: self.use_selected())
        self.list.currentItemChanged.connect(lambda *_: self._update_buttons())
        pick_title = QLabel("Models")
        pick_title.setObjectName("dim")

        mode_title = QLabel("Mode")
        mode_title.setObjectName("dim")
        self.mode = QComboBox()
        for name, prof in jconfig.profiles().items():
            self.mode.addItem(MODES.get(name, f"{name}: {prof.get('description', '')}"), name)
            self.mode.setItemData(self.mode.count() - 1, prof.get("description", ""), Qt.ItemDataRole.ToolTipRole)
        self._sync_mode()
        self.mode.currentIndexChanged.connect(lambda _: self.use_mode())

        self.retime_btn = QPushButton("Measure speed again")
        self.retime_btn.clicked.connect(self.measure)
        self.use_btn = QPushButton("Use this model")
        self.use_btn.setObjectName("primary")
        self.use_btn.clicked.connect(self.use_selected)
        close = QPushButton("Done")
        close.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addWidget(self.retime_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.use_btn)
        buttons.addWidget(close)

        note = QLabel("Jester sends screenshots and screen text to the model you choose. Your key stays on this "
                      "computer and never appears in logs. Cost per task is an estimate at OpenRouter's lowest "
                      "listed price; speed is measured on your key.")
        note.setObjectName("dim")
        note.setWordWrap(True)
        self.voice_line = QLabel(voice.describe(self.cfg))
        self.voice_line.setObjectName("dim")
        self.voice_line.setWordWrap(True)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        for w in (title, intro):
            lay.addWidget(w)
        lay.addLayout(row)
        lay.addWidget(self.status)
        lay.addWidget(mode_title)
        lay.addWidget(self.mode)
        lay.addWidget(pick_title)
        lay.addWidget(self.list, 1)
        lay.addLayout(buttons)
        lay.addWidget(self.voice_line)
        lay.addWidget(note)
        self._busy = False
        self._update_buttons()

        existing = get_secret("OPENROUTER_API_KEY")
        if existing:
            self.key = existing
            self.field.setPlaceholderText(f"OpenRouter key saved (…{existing[-4:]}). Paste a new one to replace it.")
            self._start(self._load, existing, False)
        elif get_secret("GEMINI_API_KEY"):
            self._set_status("A Gemini key is saved: Jester uses Gemini's free tier. Paste an OpenRouter key for "
                             "more models.", "ok")
        else:
            self._set_status("Paste your key above and press Save key. The models appear here, with the one "
                             "Jester picks for you selected.", "info")

    # ------------------------------------------------------------ actions

    def save_key(self) -> None:
        value = self.field.text().strip()
        if not value or self._busy:
            return
        name = onboard.detect_key(value)
        if name not in ("OPENROUTER_API_KEY", "GEMINI_API_KEY"):
            if name:
                where = onboard.save_key(name, value)
                self._pending_file_key = (name, value) if where == "session" else None
                self.field.clear()
                self._set_status(f"Saved {name} ({self._where(where)}). For the models, paste an OpenRouter "
                                 f"(sk-or-…) or Gemini (AIza…) key.{self._session_note()}", "ok")
            else:
                self._set_status("That doesn't look like an OpenRouter key (starts with sk-or-) or a Gemini key "
                                 "(starts with AIza).", "error")
            return
        self.field.clear()
        if name == "OPENROUTER_API_KEY":
            self._start(self._load, value, True)
        else:
            self._start(self._gemini, value)

    def measure(self) -> None:
        if self.key and self.suggestions and not self._busy:
            self._start(self._time, self.key, None, True)

    def use_selected(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        self._apply(item.data(Qt.ItemDataRole.UserRole), announce=True)

    def _where(self, where: str) -> str:
        if where == "keychain":
            return "OS keychain"
        if where == "session":
            return "no OS keychain here, so only until Jester closes"
        return f"{where}, a private file"

    def _link(self, url: str) -> None:
        if url == "jester:save-file":
            pending = getattr(self, "_pending_file_key", None)
            if pending:
                path = onboard.save_key(*pending, store="file")
                self._pending_file_key = None
                self._set_status(f"Key saved in {path}, readable only by your account. Delete that file to remove "
                                 "it.", "ok")
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl(url))

    def _session_note(self) -> str:
        if not getattr(self, "_pending_file_key", None):
            return ""
        return (' This computer has no OS keychain, so the key is kept only until Jester closes. '
                '<a style="color:#C4B5FD" href="jester:save-file">Save it in a private file</a> to keep it.')

    def use_mode(self) -> None:
        name = self.mode.currentData()
        if not name or name == self.cfg.profile:
            return
        try:
            path = onboard.save_profile(name, self.cfg.source or None)
            if name in OWN_MODELS:  # the profile's own chain, not the model picked below
                path = onboard.save_roles({"planner": None, "grounder": None}, path)
        except Exception as e:
            self._set_status(f"Couldn't save the mode: {e}", "error")
            self._sync_mode()
            return
        self._reload(path)
        extra = " It uses its own models; picking one below switches back to Instant." if name in OWN_MODELS else ""
        self._set_status(f"Saved. Mode: <b>{MODES.get(name, name).split(':', 1)[0]}</b>.{extra}", "ok")

    def _sync_mode(self) -> None:
        i = self.mode.findData(self.cfg.profile)
        if i >= 0 and i != self.mode.currentIndex():
            self.mode.blockSignals(True)
            self.mode.setCurrentIndex(i)
            self.mode.blockSignals(False)

    # ------------------------------------------------------------ background work

    def _start(self, fn: Callable[..., None], *args: Any) -> None:
        def run() -> None:
            self.sig.busy.emit(True)
            try:
                fn(*args)
            except Exception as e:  # noqa: BLE001  (show it, never crash the window)
                self.sig.status.emit(redact(f"Something went wrong: {e}"), "error")
            finally:
                self.sig.busy.emit(False)
        threading.Thread(target=run, name="jester-setup", daemon=True).start()

    def _load(self, key: str, new: bool) -> None:
        self.sig.status.emit("Checking the key…" if new else "Loading models…", "info")
        info = picks.key_info(key)
        if not info["ok"]:
            self.sig.status.emit(info["error"], "error")
            return
        if new:
            where = onboard.save_key("OPENROUTER_API_KEY", key)
            self.key = key
            self._pending_file_key = ("OPENROUTER_API_KEY", key) if where == "session" else None
            self.sig.status.emit(f"Key saved ({self._where(where)}). Loading models…", "info")
        models = picks.fetch_models()
        sugg = picks.suggest(models)
        self.sig.models.emit(sugg, models, bool(info["has_credits"]))
        self._time(key, models)

    def _time(self, key: str, models: list[dict[str, Any]] | None = None, force: bool = False) -> None:
        models = models if models is not None else self.models  # this runs off the UI thread: no shared state
        ids = picks.candidates(picks.suggest(models), models=models)
        if force:
            self.sig.status.emit(f"Measuring speed: one tiny request to each of {len(ids)} models…", "info")
        self.sig.timed.emit(picks.measure_cached(key, ids, force=force))  # today's numbers are reused

    def _gemini(self, key: str) -> None:
        self.sig.status.emit("Checking the key…", "info")
        try:
            r = httpx.get(GEMINI_MODELS, headers={"x-goog-api-key": key}, params={"pageSize": 1}, timeout=15)
        except httpx.HTTPError as e:
            self.sig.status.emit(f"Couldn't reach Google ({type(e).__name__}).", "error")
            return
        if r.status_code in (400, 401, 403):
            self.sig.status.emit("Google rejected this key. Copy it again from aistudio.google.com/apikey.", "error")
            return
        where = onboard.save_key("GEMINI_API_KEY", key)
        self._pending_file_key = ("GEMINI_API_KEY", key) if where == "session" else None
        if not get_secret("OPENROUTER_API_KEY"):
            path = onboard.save_roles(onboard.gemini_only_roles(), self.cfg.source or None)
            self.sig.reload.emit(path)
            self.sig.status.emit("Key saved. Jester will use Gemini Flash on the free tier for everything. Paste "
                                 "an OpenRouter key any time for more models." + self._session_note(), "ok")
        else:
            self.sig.status.emit("Gemini key saved. It's the last fallback after your OpenRouter models."
                                 + self._session_note(), "ok")

    # ------------------------------------------------------------ results (UI thread)

    def _got_models(self, sugg: list[dict[str, Any]], models: list[dict[str, Any]], has_credits: bool) -> None:
        self.models, self.has_credits = models, has_credits
        self._fill(sugg)
        current = onboard.current_choice(self.cfg) if self.cfg.source else None
        if current in {s["id"] for s in sugg} and (has_credits or str(current).endswith(":free")):
            chosen = current  # keep what was chosen before
        else:
            chosen = picks.default_choice(sugg, has_credits)  # first time (or no credits): pick for the user
            if chosen:
                self._apply(chosen, announce=False)
        self._select(chosen)
        name = next((s["name"] for s in sugg if s["id"] == chosen), chosen)
        if not has_credits:
            self._set_status(f"This OpenRouter account has no credits, so Jester chose the free model, <b>{name}</b>"
                             " (free models have a daily request limit). Add credits at "
                             '<a style="color:#C4B5FD" href="https://openrouter.ai/credits">openrouter.ai/credits</a>'
                             " to use the others.", "warn")
        else:
            self._set_status(f"Jester will use <b>{name}</b>. Measuring speed…{self._session_note()}",
                             "warn" if self._session_note() else "ok")

    def _got_times(self, latency: dict[str, float | None]) -> None:
        self.latency = latency
        keep = self._selected_id()
        self._fill(picks.suggest(self.models, latency=latency))
        self._select(keep)
        fast = next((s for s in self.suggestions if "fastest" in s["labels"]), None)
        now = onboard.current_choice(self.cfg)
        using = next((s["name"] for s in self.suggestions if s["id"] == now), now or "your models")
        if fast:
            self._set_status(f"Jester will use <b>{using}</b>. Fastest on your connection: <b>{fast['name']}</b> "
                             f"({fast['latency_s']:.2f} s). Select a model and press <b>Use this model</b> to "
                             "switch." + self._session_note(),
                             "ok" if self.has_credits and not self._session_note() else "warn")
        else:
            self._set_status("No model answered the speed test. Check your OpenRouter credits and try again.", "warn")

    def _fill(self, sugg: list[dict[str, Any]]) -> None:
        self.suggestions = sugg
        self.list.clear()
        for s in sugg:
            labels = " · ".join(x.capitalize() for x in s["labels"])
            cost = "free (daily limit)" if s["free"] else ("price unknown" if s["cost_task"] is None
                                                           else f"from ${s['cost_task']:.4f} per 20-step task")
            t = s.get("latency_s")
            speed = f" · {t:.2f} s reply" if t is not None else (" · no answer" if s["id"] in self.latency else "")
            using = "   ✓ in use" if s["id"] == self._in_use() else ""
            item = QListWidgetItem(f"{labels}{using}\n{s['name']}  —  {cost}{speed}")
            item.setData(Qt.ItemDataRole.UserRole, s["id"])
            item.setToolTip(s["id"])
            self.list.addItem(item)
        self._update_buttons()

    def _in_use(self) -> str | None:
        refs = self.cfg.roles.get("planner") or []
        return refs[0].split(":", 1)[1] if refs and str(refs[0]).startswith("openrouter:") else None

    def _refresh_rows(self) -> None:
        keep = self._selected_id()
        self._fill(self.suggestions)
        self._select(keep)

    def _select(self, mid: str | None) -> None:
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole) == mid:
                self.list.setCurrentRow(i)
                return

    def _selected_id(self) -> str | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _apply(self, mid: str, announce: bool) -> None:
        path = onboard.save_roles(onboard.roles_to_save(mid, self.has_credits), self.cfg.source or None)
        if self.cfg.profile in OWN_MODELS and announce:  # a model pick only means something in instant/fast-cheap
            path = onboard.save_profile(jconfig.DEFAULT_PROFILE, path)
        self._reload(path)
        if announce:
            name = next((s["name"] for s in self.suggestions if s["id"] == mid), mid)
            self._set_status(f"Saved. Jester will use <b>{name}</b>, with the default models as fallbacks.", "ok")

    def _reload(self, path: Any = None) -> None:
        self.cfg = jconfig.load(path or self.cfg.source or None)
        self.voice_line.setText(voice.describe(self.cfg))
        self._sync_mode()
        if self.suggestions:
            self._refresh_rows()
        if self.on_saved:
            self.on_saved()

    def _set_status(self, text: str, tone: str = "info") -> None:
        color = {"ok": STATE_COLORS["done"], "warn": STATE_COLORS["approval"], "error": STATE_COLORS["error"]}.get(
            tone, STATE_COLORS["thinking"])
        self.status.setText(f'<span style="color:{color}">●</span>&nbsp; {text}')
        self.status.show()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._update_buttons()

    def _update_buttons(self) -> None:
        self.save_btn.setEnabled(not self._busy)
        self.retime_btn.setEnabled(not self._busy and bool(self.suggestions))
        self.use_btn.setEnabled(self.list.currentItem() is not None)


def run_setup(cfg: jconfig.Config | None = None) -> int:
    """`jester setup`: the window on its own."""
    from .app import ensure_qapp, jester_icon

    app = ensure_qapp()
    w = SetupWindow(cfg)
    w.setWindowIcon(jester_icon())
    w.show()
    w.raise_()
    w.activateWindow()
    w.finished.connect(app.quit)
    return app.exec()

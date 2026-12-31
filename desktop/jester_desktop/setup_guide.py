"""Provider setup choices. Hardware is read once on request. Browsing never runs a model."""
from __future__ import annotations

import threading
from urllib.parse import urlsplit

from jester_core import keys
from jester_core.config import expand_url
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QFrame, QVBoxLayout, QWidget

from .widgets import FlowLayout, button, label


def advice(cfg):
    from . import capacity as cap
    try:
        total, free = cap.memory()
        cpu, count = cap.processor(), cap.logical_processors()
        if not cpu or count <= 0 or not 0 < free <= total:
            raise ValueError
        tier = cap.profile(cpu, count, total, cfg.browser.get("capacity", "auto"))
    except (OSError, ImportError, ValueError, KeyError, AttributeError):
        return "key", "Hardware information is unavailable. A hosted model avoids loading weights here."
    note = f"{tier.title()} · {count} CPU threads · {free / cap.GIB:.1f} of {total / cap.GIB:.1f} GiB available. "
    if tier == "economy" or free < 4 * cap.GIB:
        return "free", note + "Try a hosted free tier to keep memory use low."
    if tier in ("performance", "workstation") and free >= 8 * cap.GIB:
        return "local", note + "Try a small installed model first. Speed and fit depend on the model."
    return "key", note + "A hosted key leaves more memory for the apps you control."


def loopback(cfg):
    try:
        url = urlsplit(expand_url(cfg.providers["ollama"]["base_url"]))
        return (url.scheme in ("http", "https") and url.hostname in ("localhost", "127.0.0.1", "::1")
                and not url.username and not url.password and not url.query and not url.fragment)
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


CHOICES = {
    "free": ("Try free AI providers", "Browse free models",
             "Hosted models can receive screen content. A provider key and quota may be required. Check account billing, voice and fallbacks separately."),
    "key": ("Use my API key", "Choose provider",
            "Choose the provider that issued your key below. Saving checks it with that provider. Hosted calls can incur charges."),
    "local": ("Run on this computer", "Browse local models",
              "Use installed Ollama models. A server can forward requests. Check voice, research and every fallback before sending private data."),
    "server": ("Connect my AI server", "Add server",
               "Use an OpenAI-compatible endpoint you trust. It can receive task text, screenshots and any key you provide for it."),
    "subscription": ("Use my ChatGPT plan", "Continue with ChatGPT",
                     "Sign in on OpenAI's own page and agree that Jester uses your plan. OpenAI then gets task text and screenshots, within your plan's limits. "
                     "Speech isn't included. Claude Pro and Max can't be used this way: Anthropic doesn't allow it in other apps. "
                     "Never paste a login cookie or password here."),
}


class Guide(QFrame):
    def __init__(self, page, first):
        super().__init__()
        self.page = page
        self.setObjectName("row")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 12)
        self.toggle = button("Choose how to run Jester", self.toggle_open, "link")
        lay.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        self.body = QWidget()
        content = QVBoxLayout(self.body)
        content.setContentsMargins(0, 2, 0, 0)
        self.choice = QComboBox()
        self.choice.setAccessibleName("How to run Jester")
        for key, (title, _, _) in CHOICES.items():
            self.choice.addItem(title, key)
        self.choice.setCurrentIndex(self.choice.findData("key"))
        content.addWidget(self.choice)
        self.reason = label("", "dim")
        self.reason.hide()
        content.addWidget(self.reason)
        self.detail = label("", "dim")
        content.addWidget(self.detail)
        actions = FlowLayout()
        self.next = button("", self.go, "primary")
        self.suggest = button("Recommend for this PC", self.recommend)
        self.check = button("Test Ollama", self.test_local)
        for b in (self.next, self.suggest, self.check):
            actions.addWidget(b)
        content.addLayout(actions)
        self.size = QComboBox()
        self.size.setAccessibleName("Which model to download")
        self.size.currentIndexChanged.connect(self.pick_size)
        content.addWidget(self.size)
        self.download = button("Download and test", self.install)
        self.use_model = button("Use for screen tasks", self.apply_install)
        self.progress = label("", "dim")
        self.cancel = self.offer = self.verified = None
        content.addWidget(self.progress)
        content.addWidget(self.download, 0, Qt.AlignmentFlag.AlignLeft)
        content.addWidget(self.use_model, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.body)
        self.choice.currentIndexChanged.connect(self.update_choice)
        self.update_choice()
        self.body.setVisible(first)

    def toggle_open(self):
        self.body.setVisible(self.body.isHidden())

    def update_choice(self):
        key = self.choice.currentData()
        _, action, text = CHOICES[key]
        self.reason.hide()
        ready = key != "local" or loopback(self.page.cfg())
        if not ready:
            text = "Ollama points outside this computer or has an invalid address. Review the endpoint before using it."
        self.detail.setText(text)
        self.next.setText(action)
        self.next.setEnabled(ready)
        local = key == "local" and ready
        self.check.setVisible(local)
        self.progress.setVisible(local)
        self.size.setVisible(False)
        self.download.setVisible(local and self.verified is None)
        self.use_model.setVisible(local and self.verified is not None)
        if local and self.verified is None and self.cancel is None:
            self.refresh_offer()

    def refresh_offer(self):
        from . import local_install
        try:
            fit = local_install.choices(self.page.cfg())
        except local_install.SetupError as error:
            self.progress.setText(str(error))
            self.offer = None
            self.download.setText("Check hardware again")
            return
        self.size.blockSignals(True)
        self.size.clear()
        for m in fit:
            self.size.addItem(f"{m.name}, {m.size / 1e9:.1f} GB, " + ("sees the screen" if m.sees else "reads app labels only")
                              + (" (suggested)" if m is fit[0] else ""), m)
        self.size.setCurrentIndex(0)
        self.size.blockSignals(False)
        self.size.setVisible(len(fit) > 1)
        self.pick_size()

    def pick_size(self):
        self.offer = self.size.currentData()
        if self.offer is None:
            return
        how = "This model also gets a picture of the screen and can find a spot in it; larger ones are slower." if self.offer.sees else "This text model uses app labels."
        self.progress.setText(
            f"Ollama must be running. Download {self.offer.name} ({self.offer.size / 1e9:.2f} GB) "
            "from the Ollama registry if missing, verify the model and test a fixed prompt locally. "
            f"{how} Your settings stay unchanged until you choose it.")
        self.download.setText("Download and test")

    def install(self):
        from . import local_install
        if self.cancel is not None:
            self.cancel.set()
            self.download.setEnabled(False)
            self.progress.setText("Stopping after the current network operation…")
            return
        if self.offer is None:
            self.refresh_offer()
            return
        cfg, model = self.page.cfg(), self.offer
        cancel = self.cancel = threading.Event()
        self.download.setText("Stop setup")
        self.progress.setText("Checking local Ollama…")
        self.choice.setEnabled(False)
        self.size.setEnabled(False)
        self.suggest.setEnabled(False)
        self.check.setEnabled(False)

        def send(fn):
            try:
                self.page._later.call.emit(fn)
            except RuntimeError:
                cancel.set()

        def report(text):
            send(lambda: self.progress.setText(text) if not cancel.is_set() else None)

        def finish(elapsed, error):
            self.cancel = None
            for b in (self.choice, self.suggest, self.check, self.download, self.size):
                b.setEnabled(True)
            if error or cancel.is_set():
                self.progress.setText(error or "Stopped. Your settings are unchanged.")
                self.download.setText("Retry setup")
                return
            self.verified = model
            self.download.hide()
            self.size.hide()
            self.use_model.show()
            self.progress.setText(
                f"{model.name} passed the local reply test in {elapsed:.2f} s. Using it replaces the screen planner"
                + (" and the pixel finder, turns off the separate clicker" if model.sees else ", turns off the separate clicker and pixel finder")
                + " and removes screen model fallbacks. "
                "Voice, research overrides and connected tools remain unchanged and may send data elsewhere.")

        def run():
            elapsed, error = None, ""
            try:
                elapsed = local_install.install(cfg, model, cancel, report)
            except local_install.SetupError as e:
                error = str(e)
            except Exception:
                error = "Setup failed. Check Ollama and retry."
            send(lambda: finish(elapsed, error))

        threading.Thread(target=run, name="jester-model-setup", daemon=True).start()

    def apply_install(self):
        from . import local_install
        if self.verified is None:
            return
        try:
            path = local_install.use_for_screen(self.page.cfg(), self.verified)
            self.page.saved(path)
        except local_install.SetupError as error:
            self.progress.setText(str(error))
            return
        except (OSError, ValueError):
            self.progress.setText("Could not save the planner. Check your settings file.")
            return
        self.verified = None
        self.update_choice()
        self.page.say("Local screen planner saved. Review voice and research destinations in Models.", "ok")

    def recommend(self):
        choice, reason = advice(self.page.cfg())
        self.choice.setCurrentIndex(self.choice.findData(choice))
        self.reason.setText(reason)
        self.reason.show()

    def test_local(self):
        if loopback(self.page.cfg()):
            self.page.test("ollama")

    def go(self):
        page = self.page
        kind = self.choice.currentData()
        if page.busy or not self.next.isEnabled():
            return
        if kind in ("local", "free"):
            if kind != "local" or loopback(page.cfg()):
                page.browse(kind)
        elif kind == "server":
            if page.editing != "+":
                page.edit("+")
            page.scroll.ensureWidgetVisible(page.c_name)
        elif kind == "subscription":
            page.scroll.ensureWidgetVisible(page.provider_rows["chatgpt"])
            if not keys.row(page.cfg(), "chatgpt").source:
                page.sign_in("chatgpt")
        elif kind == "key":
            page.scroll.ensureWidgetVisible(page.provider_rows["openrouter"])

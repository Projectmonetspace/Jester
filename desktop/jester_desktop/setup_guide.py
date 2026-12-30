"""Provider setup choices. Hardware is read once on request. Browsing never runs a model."""
from __future__ import annotations

from urllib.parse import urlsplit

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
    "subscription": ("Connect a subscription", "Sign-in unavailable",
                     "This build has no subscription sign-in integration. A chat subscription may exclude API access. Never paste a login cookie or password here."),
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
        self.next.setEnabled(ready and key != "subscription")
        self.check.setVisible(key == "local" and ready)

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
        elif kind == "key":
            page.scroll.ensureWidgetVisible(page.provider_rows["openrouter"])

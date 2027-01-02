"""The guide for connected programs, and their bug reports: shown to you, never sent."""
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from PySide6.QtWidgets import QDialog

from jester_desktop import agent_report, agent_tools
from test_agent_link import link, session  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]


def test_the_guide_names_only_tools_that_exist():
    text = agent_report.guide()
    real = {t["name"] for run in agent_tools.RUNS for t in agent_tools.offered(run, "live", True, True)}
    assert real >= set(re.findall(r"jester_[a-z_]+", text)) and len(text) < 8000
    for inside in ("area: screen", "detail: image", "places: thousandths", "show_desktop", "Renew access", "Restart as administrator", "jester_report"):
        assert inside in text


def test_a_program_gets_it_from_jester_or_from_the_web(link):  # noqa: F811
    s = session(link)
    assert agent_report.GUIDE in s.call("jester_info", {})["stuck"]
    got = s.call("jester_info", {"guide": True})
    assert got["guide"] == agent_report.guide() and got["online"] == agent_report.GUIDE
    assert (ROOT / agent_report.GUIDE.split("/blob/main/")[1]).is_file()
    link.take(link.p)
    assert "guide" in s.call("jester_info", {"guide": True})            # it holds nothing of yours
    assert "guide true" in agent_tools.HOW
    with pytest.raises(ValueError):
        s.call("jester_info", {"guide": "yes"})


def test_a_report_is_shown_and_not_sent(link, monkeypatch):  # noqa: F811
    opened = []
    monkeypatch.setattr(agent_report.QDesktopServices, "openUrl", lambda url: opened.append(url.toString(url.ComponentFormattingOption.FullyEncoded)))
    s = session(link)
    key = "sk-or-v1-" + "a1b2" * 16
    got = s.call("jester_report", {"tried": "Open Paint", "happened": f"jester_open_app failed in {Path.home()}/x with {key}"})
    assert got["state"] == "shown" and "Nothing was sent" in got["reason"] and not opened
    w = link.bug
    assert isinstance(w, QDialog)                                      # Jester's look is made for these; on a plain widget its light text stood on light grey
    assert w.isVisible() and key not in w.parts["happened"].toPlainText() and str(Path.home()) not in w.parts["happened"].toPlainText()
    assert s.call("jester_report", {"tried": "a", "happened": "b"})["state"] == "unavailable"           # never a pile of them
    w.parts["happened"].setPlainText("It failed & stopped #1")
    w.open_btn.click()
    url = urlsplit(opened[0])
    form = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert url.netloc == "github.com" and url.path.endswith("/issues/new") and form["happened"] == "It failed & stopped #1" and form["asked"] == "Open Paint"
    assert link.bug is None and s.call("jester_report", {"tried": "a", "happened": "b"})["state"] == "unavailable"     # nor one after the other
    link.bug_after = 0
    assert s.call("jester_report", {"tried": "a", "happened": "b"})["state"] == "shown"
    link.close()
    assert link.bug is None


def test_the_form_on_github_has_these_fields():
    form = (ROOT / ".github/ISSUE_TEMPLATE/bug_report.yml").read_text(encoding="utf-8")
    ids = set(re.findall(r"^\s+id: (\w+)", form, re.M))
    url = parse_qs(urlsplit(agent_report.link("a", "b", "Codex")).query)
    assert set(url) - {"template"} <= ids and url["system"][0] in form


@pytest.mark.parametrize("args", [{}, {"tried": "x"}, {"tried": "x", "happened": " "}, {"tried": "x" * 601, "happened": "y"}, {"tried": "x", "happened": "y", "z": 1}])
def test_half_a_report_is_none(link, args):  # noqa: F811
    with pytest.raises(ValueError):
        session(link).call("jester_report", args)
    assert link.bug is None


def test_without_access_nobody_opens_windows(link):  # noqa: F811
    s = session(link)
    link.take(link.p)
    with pytest.raises(ValueError):
        s.call("jester_report", {"tried": "x", "happened": "y"})
    assert link.bug is None

"""Jester's voice on the desktop: commands per system, speaking and stopping, echo and barge-in."""

from __future__ import annotations

import base64
import os
import shutil
import sys
import time
from types import SimpleNamespace

import pytest

from jester_core.config import load
from jester_desktop import speak


def _which(*have):
    return lambda name: f"/usr/bin/{name}" if name in have else None


def test_windows_uses_the_built_in_voice_with_the_text_safely_encoded():
    cmd = speak.command("It's \"done\" — ठीक है", "hi", platform="win32", which=_which("powershell"))
    assert cmd[:4] == ["/usr/bin/powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
    script = base64.b64decode(cmd[4]).decode("utf-16-le")
    assert "System.Speech" in script and "Culture.Name -like 'hi*'" in script and "exit 3" in script
    assert "done" not in script  # the text itself only travels base64-encoded
    assert speak.command("hi", platform="win32", which=_which()) is None


def test_mac_and_linux_commands():
    assert speak.command("Done", platform="darwin", which=_which("say"))[-2:] == ["--", "Done"]
    assert speak.command("ठीक है", "hi", platform="darwin", which=_which("say")) is None   # no Hindi voice installed
    assert "-v" in speak.command("ठीक है", "hi", platform="darwin", which=_which("say"), mac_voices=("Alex", "Lekha"))
    assert speak.command("Done", platform="linux", which=_which("espeak-ng"))[:3] == ["espeak-ng", "-v", "en"]
    assert speak.command("ठीक", "hi", platform="linux", which=_which("espeak"))[:3] == ["espeak", "-v", "hi"]
    assert speak.command("Done", platform="linux", which=_which("spd-say"))[0] == "spd-say"
    assert speak.command("Done", platform="linux", which=_which()) is None


class _Proc:
    def __init__(self, cmd, **kw):
        self.cmd, self.done, self.killed = cmd, False, False

    def poll(self):
        return 0 if self.done or self.killed else None

    def wait(self):
        while not (self.done or self.killed):
            time.sleep(0.01)

    def terminate(self):
        self.killed = True


def test_speaker_says_one_thing_at_a_time_and_knows_its_own_echo(monkeypatch):
    monkeypatch.setattr(speak, "command", lambda text, lang="en", **kw: ["fake", text])
    started: list[_Proc] = []
    now = [10.0]

    def run(cmd, **kw):
        started.append(_Proc(cmd))
        return started[-1]

    s = speak.Speaker({"speak_rate": 2}, runner=run, clock=lambda: now[0])
    assert s.say("**Done.** I sent Sam the email about lunch.") and started[0].cmd == ["fake", "Done. I sent Sam the email about lunch."]
    assert s.speaking and s.is_echo("I sent Sam the email") and not s.is_echo("stop")
    assert s.say("Next one") and started[0].killed            # a new reply cuts off the old one
    s.stop()
    assert started[1].killed and not s.speaking
    assert s.say("I found forty flights to Goa and the cheapest one leaves on Friday morning at six.") and s.said()
    now[0] += 1
    s.stop()
    assert s.said()                                           # its last words may still arrive
    now[0] += 3
    assert not s.said() and not s.is_echo("the cheapest one")  # it was cut off long before their end: from now on that's you
    now[0] += 60
    assert not s.is_echo("next one")                          # long after it spoke: that's you
    assert not s.say("   ")


def test_hands_free_ignores_its_own_voice_and_stops_talking_when_you_speak():
    from jester_desktop.listen import HandsFree
    said = "Done. I sent Sam the email about lunch."
    ev, barged = [], []
    hf = HandsFree(load(None), on_command=ev.append, engaged=lambda: True,
                   said=lambda: said, on_barge=lambda: barged.append(1),
                   transcriber=SimpleNamespace(transcribe=lambda pcm: SimpleNamespace(text="")))
    assert hf.hear("I sent Sam the email about lunch") == "echo" and ev == [] and barged == []
    assert hf.hear("open spotify") == "command" and ev == ["open spotify"] and barged == [1]
    # its voice and yours in one recording: your part counts
    assert hf.hear("I sent Sam the email open YouTube") == "command" and ev[-1] == "open YouTube"
    assert hf.hear("I sent Sam the email about Jester, what's the weather") == "command" and ev[-1] == "what's the weather"


@pytest.mark.skipif(sys.platform not in ("win32", "darwin"), reason="renders real speech with the system voice")
def test_the_system_voice_really_renders_speech(tmp_path):
    out = str(tmp_path / ("hello.wav" if sys.platform == "win32" else "hello.aiff"))
    cmd = speak.command("Hello from Jester", out=out)
    assert cmd is not None
    import subprocess
    subprocess.run(cmd, check=True, timeout=60)
    assert os.path.getsize(out) > 1000

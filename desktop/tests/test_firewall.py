"""Windows' firewall and the phone: which rules let it in, and the one command that changes them."""
from __future__ import annotations

import subprocess
import sys

import pytest
from jester_desktop import firewall as fw

EXE = r"C:\Users\Sam\Jester\Jester.exe"
ALL = set(fw.PROFILES)


def rule(action="Allow", proto=6, app=EXE, **kw):
    more = "".join(f"{k}={v}|" for k, vs in kw.items() for v in (vs if isinstance(vs, list) else [vs]))
    return f"v2.33|Action={action}|Active=TRUE|Dir=In|Protocol={proto}|" + (f"App={app}|" if app else "") + more + "Name=x|"


def shut(*rules, on=ALL, proto=6):
    return fw.closed(rules, on, EXE, 47832, proto)


def test_without_a_rule_nobody_gets_in():
    assert shut() == ALL
    assert shut(on=set()) == set()                                    # the firewall is off
    assert shut(rule(app=r"C:\other.exe"), rule(proto=17), rule(LPort="80")) == ALL
    assert shut(rule().replace("Active=TRUE", "Active=FALSE")) == ALL
    assert shut(rule().replace("Dir=In", "Dir=Out")) == ALL


def test_a_rule_for_the_program_or_the_port_lets_it_in():
    assert shut(rule()) == set() == shut(rule(app="", LPort="47832")) == shut(rule(app=EXE.upper()))
    assert shut(rule(LPort2_10="47000-48000")) == set() and shut(rule(LPort2_10="1-80")) == ALL
    assert shut(rule(RA4="LocalSubnet")) == set() and shut(rule(RA4="10.1.2.3")) == ALL


def test_what_a_cancel_in_windows_question_leaves_blocks_and_wins():
    """Pressing Cancel leaves a rule that blocks, and Windows lets it win over every rule that allows."""
    assert shut(rule(), rule("Block", Profile="Public")) == {"Public"}
    assert shut(rule(), rule("Block")) == ALL


def test_private_only_is_closed_on_a_public_network():
    assert shut(rule(Profile=["Private", "Domain"])) == {"Public"}


def test_the_command_only_touches_jester():
    c = fw.command(EXE, 47832)
    assert c.count(f'program="{EXE}"') == 3 and c.count("localport=47832") == 2 and "remoteip=localsubnet" in c and "remoteip=any" not in c
    assert "protocol=TCP" in c and "protocol=UDP" in c
    assert "remoteip=any" in fw.command(EXE, 47832, far=True)
    assert "name=all" not in fw.command(r"C:\Python\python.exe", 47832, own=False)       # other programs' rules stay
    for bad in ('C:\\a" & del x & ".exe', r"C:\%PATH%\j.exe"):
        with pytest.raises(ValueError):
            fw.command(bad, 47832)


@pytest.mark.skipif(sys.platform == "win32", reason="not Windows")
def test_elsewhere_there_is_nothing_to_say():
    assert fw.state(47832) == ""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own firewall")
def test_on_a_real_windows(monkeypatch, tmp_path):
    """The real rules of this computer: blocked as after a Cancel, then let in by our command (the test machine is an administrator)."""
    exe = str(tmp_path / "Jester & Co" / "Jester.exe")
    monkeypatch.setattr(fw, "program", lambda: exe)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    rules, _ = fw._read()
    assert rules
    monkeypatch.setattr(fw, "_read", lambda real=fw._read: (real()[0], ALL))       # as if it were on everywhere

    def run(line):
        return subprocess.run(f'cmd.exe /d /s /c "{line}"', capture_output=True, text=True, timeout=60)

    try:
        assert fw.state(47832) == "closed"
        for p in ("TCP", "UDP"):
            r = run(f'netsh advfirewall firewall add rule name="jester.exe" dir=in action=block program="{exe}" protocol={p}')
            assert r.returncode == 0, r.stdout
        assert fw.state(47832) == "closed"
        r = run(fw.command(exe, 47832))
        assert r.returncode == 0, r.stdout + r.stderr
        assert fw.state(47832) == "open"
        assert fw.state(47833) == "closed"
        assert fw.allow(47832) == "" and fw.state(47832) == "open"                  # through Windows' own question, silent for the runner
    finally:
        run(f'netsh advfirewall firewall delete rule name=all program="{exe}"')
    assert fw.state(47832) == "closed"

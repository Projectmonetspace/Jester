"""packaging/release_notes.py: a release lists the files it has, no others, whoever attaches first."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

PATH = Path(__file__).parents[2] / "packaging/release_notes.py"
spec = importlib.util.spec_from_file_location("release_notes", PATH)
notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notes)

APK = ["jester-1.2.3.apk", "SHA256SUMS.txt"]
DESKTOP = ["jester-1.2.3-windows-x64-setup.exe", "jester-1.2.3-windows-x64.zip", "jester_1.2.3_amd64.deb",
           "jester-1.2.3-linux-x64.tar.gz", "jester-1.2.3-py3-none-any.whl", "jester_core-1.2.3-py3-none-any.whl"]
MAC = ["jester-1.2.3-macos-arm64.dmg", "jester-1.2.3-macos-arm64.zip"]


class GitHub:
    """`gh release …`, with other workflows that act between two of our calls."""

    def __init__(self, *meanwhile):
        self.body, self.assets, self.meanwhile = None, [], list(meanwhile)

    def __call__(self, _, verb, tag, *a):
        if verb == "create":
            if self.body is not None:
                raise subprocess.CalledProcessError(1, "gh")
            self.body = Path(a[a.index("--notes-file") + 1]).read_text(encoding="utf-8")
        elif verb == "upload":
            self.assets += [Path(f).name for f in a[:-1] if Path(f).name not in self.assets]
        elif verb == "edit":
            if self.meanwhile:
                self.meanwhile.pop(0)(self)
            self.body = Path(a[a.index("--notes-file") + 1]).read_text(encoding="utf-8")
        elif verb == "view":
            return json.dumps({"body": self.body.replace("\n", "\r\n"), "assets": [{"name": n} for n in self.assets]})
        return ""


def rows(body: str) -> list[str]:
    part = body.split("<!-- files:downloads -->")[1].split("<!-- /files:downloads -->")[0]
    return [r.split("`")[1] for r in part.splitlines() if r.startswith("|") and "`" in r]


def add(gh: GitHub, files: list[str]) -> None:
    notes.publish("v1.2.3", files, gh, lambda s: None)


def test_only_files_that_exist_are_listed():
    gh = GitHub()
    add(gh, APK)
    assert rows(gh.body) == ["jester-<version>.apk"]
    assert "**Android:** if it says" in gh.body and "**macOS:** the first open" not in gh.body and "SmartScreen may" not in gh.body
    add(gh, DESKTOP)
    assert len(rows(gh.body)) == 6 and not any("macos" in r for r in rows(gh.body))
    assert "SmartScreen may warn" in gh.body and "**macOS:** the first open" not in gh.body
    add(gh, MAC)                                             # the Mac came a day later
    assert len(rows(gh.body)) == 7 and "**macOS:** the first open" in gh.body and "needs:" not in gh.body
    assert "| File | For |\n|---|---|\n|" in gh.body


@pytest.mark.parametrize("first, second", [(APK, DESKTOP), (DESKTOP, APK)])
def test_two_workflows_at_the_same_moment(first, second):
    gh = GitHub(lambda g: g("release", "upload", "v1.2.3", *second, "--clobber"))      # attached after we looked, before we wrote
    add(gh, first)
    assert len(rows(gh.body)) == 6


def test_what_you_wrote_on_github_stays():
    gh = GitHub()
    add(gh, APK)
    gh.body = "My own words.\n" + gh.body.replace("## Downloads", "## Get it")
    add(gh, DESKTOP)
    assert gh.body.startswith("My own words.\n") and "## Get it" in gh.body and len(rows(gh.body)) == 6
    gh.body = "All mine."
    add(gh, MAC)
    assert gh.body == "All mine."


def test_a_release_published_on_github_without_text_gets_the_notes():
    gh = GitHub()
    gh.body = ""                                             # made with the button on the website
    add(gh, APK)
    assert gh.body.startswith("Jester ") and "What's new in" in gh.body and rows(gh.body) == ["jester-<version>.apk"]
    add(gh, DESKTOP)
    assert len(rows(gh.body)) == 6 and gh.body.count("## Downloads") == 1


def test_every_row_and_first_run_note_names_a_file_the_workflows_make():
    full = notes.render(notes.TEMPLATE.read_text(encoding="utf-8"), "1.2.3", APK + DESKTOP + MAC)
    template = notes.TEMPLATE.read_text(encoding="utf-8")
    assert rows(full) == rows(template) and len(rows(full)) == 7
    assert full.count("\n- **") == template.count("\n- **")

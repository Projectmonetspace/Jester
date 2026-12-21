"""Jester's voice on the desktop: replies read aloud with the voices your system already has. Free, offline, no
download, nothing sent anywhere.

- Windows: the built-in speech engine (System.Speech, through PowerShell with no window).
- macOS: `say`.
- Linux: espeak-ng, espeak or spd-say, whichever is installed.

Hindi text (Devanagari) uses a Hindi voice when one is installed; without one it isn't read aloud, only shown,
because an English voice can't read it. You can interrupt at any time: speak, and Jester stops talking. Your words
are checked against what it just said, so its own voice coming back through the speakers is never taken for you.

[voice] speak = "auto" (talk when hands-free is on), "always" or "never"; speak_rate from -10 to 10;
speak_voice for a voice by name.
"""

from __future__ import annotations

import base64
import logging
import shutil
import subprocess
import sys
import threading
import time
from typing import Any

from jester_core import speech

log = logging.getLogger(__name__)

# The macOS voices that read Hindi, best first. `say -v ?` lists what is installed.
MAC_HINDI = ("Lekha", "Kiyara", "Rishi")


def _ps_script(text: str, lang: str, rate: int, voice: str, out: str | None) -> str:
    """A PowerShell script that speaks `text`. The text travels base64-encoded, so no quoting can break it."""
    b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
    pick = ""
    if voice:
        pick = f"try {{ $s.SelectVoice('{voice.replace(chr(39), '')}') }} catch {{}}\n"
    elif lang == "hi":
        pick = ("$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'hi*' }"
                " | Select-Object -First 1\n"
                "if (-not $v) { exit 3 }\n"   # no Hindi voice: don't read Devanagari with an English one
                "$s.SelectVoice($v.VoiceInfo.Name)\n")
    target = f"$s.SetOutputToWaveFile('{out}')\n" if out else "$s.SetOutputToDefaultAudioDevice()\n"
    return ("Add-Type -AssemblyName System.Speech\n"
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
            f"{pick}{target}"
            f"$s.Rate = {max(-10, min(10, rate))}\n"
            f"$t = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{b64}'))\n"
            "$s.Speak($t)\n$s.Dispose()\n")


def command(text: str, lang: str = "en", *, platform: str | None = None, rate: int = 0, voice: str = "",
            out: str | None = None, mac_voices: tuple[str, ...] = (), which: Any = shutil.which) -> list[str] | None:
    """The command that speaks `text` on this system (or writes it to `out`), or None if there is no voice."""
    plat = platform or sys.platform
    if plat == "win32":
        exe = which("powershell") or which("pwsh")
        if not exe:
            return None
        script = _ps_script(text, lang, rate, voice, out)
        return [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand",
                base64.b64encode(script.encode("utf-16-le")).decode("ascii")]
    if plat == "darwin":
        if not which("say"):
            return None
        cmd = ["say", "-r", str(int(180 + 12 * max(-10, min(10, rate))))]
        name = voice or (next((v for v in MAC_HINDI if v in mac_voices), "") if lang == "hi" else "")
        if lang == "hi" and not name:
            return None
        if name:
            cmd += ["-v", name]
        if out:
            cmd += ["-o", out]
        return cmd + ["--", text]
    for exe in ("espeak-ng", "espeak"):
        if which(exe):
            cmd = [exe, "-v", voice or ("hi" if lang == "hi" else "en"), "-s", str(int(170 + 10 * rate))]
            return cmd + (["-w", out] if out else []) + ["--", text]
    if which("spd-say") and not out:
        return ["spd-say", "-w", "-l", "hi" if lang == "hi" else "en", "-r", str(10 * rate), "--", text]
    return None


class Speaker:
    """Says one thing at a time; saying something new or stop() cuts off what it was saying."""

    def __init__(self, voice_cfg: dict[str, Any] | None = None, *, runner: Any = subprocess.Popen,
                 clock: Any = time.monotonic) -> None:
        v = dict(voice_cfg or {})
        try:
            self.rate = int(v.get("speak_rate", 0) or 0)
        except (TypeError, ValueError):
            self.rate = 0
        self.voice = str(v.get("speak_voice", "") or "")
        self._runner, self.clock = runner, clock
        self._proc: Any = None
        self._lock = threading.Lock()
        self._said = ""
        self._until = 0.0          # when what it said stops counting as a possible echo
        self._mac_voices: tuple[str, ...] | None = None

    def available(self) -> bool:
        return command("test", platform=sys.platform) is not None

    @property
    def speaking(self) -> bool:
        p = self._proc
        return p is not None and p.poll() is None

    def say(self, text: str) -> bool:
        """Start saying `text` (cleaned and shortened for speech). False if there is no voice for it."""
        t = speech.clean(text)
        if not t:
            return False
        lang = speech.language(t)
        cmd = command(t, lang, rate=self.rate, voice=self.voice, mac_voices=self._mac() if lang == "hi" else ())
        if cmd is None:
            log.info("no %s voice on this system; the reply is only shown", lang)
            return False
        self.stop()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        try:
            with self._lock:
                self._proc = self._runner(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL, creationflags=flags)
                self._said = t
                self._until = self.clock() + len(t) / 12 + speech.rules()["echo_after_s"]  # ~12 characters a second
        except OSError as e:
            log.warning("couldn't start the voice: %s", e)
            return False
        threading.Thread(target=self._watch, args=(self._proc,), daemon=True).start()
        return True

    def _watch(self, proc: Any) -> None:
        try:
            proc.wait()
        except Exception:  # noqa: BLE001
            return
        with self._lock:
            if proc is self._proc:  # finished on its own: echoes can still arrive for a moment
                self._until = min(self._until, self.clock() + speech.rules()["echo_after_s"])

    def stop(self) -> None:
        """Stop talking now (you started speaking, or a new task began)."""
        with self._lock:
            p, self._proc = self._proc, None
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass
            if sys.platform.startswith("linux") and shutil.which("spd-say"):
                subprocess.run(["spd-say", "-C"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

    def is_echo(self, heard: str) -> bool:
        """Is this transcript Jester's own voice, picked up by the microphone while (or just after) it spoke?"""
        with self._lock:
            recent = self._said if self.clock() < self._until else ""
        return bool(recent) and speech.is_echo(heard, recent)

    def _mac(self) -> tuple[str, ...]:
        if self._mac_voices is None:
            self._mac_voices = ()
            if sys.platform == "darwin" and shutil.which("say"):
                try:
                    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=5).stdout
                    self._mac_voices = tuple(line.split()[0] for line in out.splitlines() if line.strip())
                except (OSError, subprocess.SubprocessError):
                    pass
        return self._mac_voices

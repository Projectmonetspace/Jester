"""Jester's voice on the desktop: replies read aloud with the voices your system already has (the default: free,
offline, nothing sent anywhere), or with a text-to-speech model you chose (roles.tts; the reply's text is sent to it,
and the system's voice takes over when it fails).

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
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any

from jester_core import catalogue, speech, voice
from jester_core.budget import Budget, BudgetExceeded, Hold, maybe_billed
from jester_core.config import Config, expand_url, split_ref
from jester_core.providers.base import ProviderError, raise_for_status
from jester_core.secrets import get_secret, redact

from .ptt import find_device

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


def voices() -> list[str]:
    """The names of this system's voices, as `speak_voice` takes them."""
    try:
        if sys.platform == "win32":
            import winreg
            out = []
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Speech\Voices\Tokens") as root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    with winreg.OpenKey(root, winreg.EnumKey(root, i) + r"\Attributes") as k:
                        out.append(str(winreg.QueryValueEx(k, "Name")[0]))
            return out
        if sys.platform == "darwin":
            got = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=5).stdout
            return [re.split(r"\s{2,}", ln)[0] for ln in got.splitlines() if ln.strip()]
        exe = shutil.which("espeak-ng") or shutil.which("espeak")
        got = subprocess.run([exe, "--voices"], capture_output=True, text=True, timeout=5).stdout if exe else ""
        return [ln.split()[1] for ln in got.splitlines()[1:] if len(ln.split()) > 3]
    except (OSError, subprocess.SubprocessError):
        return []


# What a character costs at worst when the model's price isn't known (dearest per-character price listed: $0.00008).
UNKNOWN_USD_PER_CHAR = 0.0001


class CloudVoice:
    """Text to speech through OpenRouter (POST /audio/speech): plays the audio as it arrives."""

    def __init__(self, cfg: Config, model: str, voice_name: str = "", client: Any = None, player: Any = None) -> None:
        self.cfg, self.model, self.voice_name = cfg, model, voice_name
        self._client, self._player = client, player
        self.budget = Budget(cfg.limits, task_limited=False)
        self._stop = threading.Event()
        self._done = threading.Event()

    # The same two calls Speaker uses on a system voice's process.
    def poll(self) -> int | None:
        return 0 if self._done.is_set() else None

    def terminate(self) -> None:
        self._stop.set()

    def wait(self) -> None:
        self._done.wait()

    def _voice(self) -> str:
        m = catalogue.cached().get(f"openrouter:{self.model}")
        names = m.voices if m is not None else []
        return self.voice_name if self.voice_name and (not names or self.voice_name in names) else (names[0] if names else "")

    def play(self, text: str) -> None:
        """Say it, blocking until done or stopped. Raises ProviderError before any sound when it can't."""
        import httpx

        m = catalogue.cached().get(f"openrouter:{self.model}")
        price = catalogue.speech_price(m) if m is not None else None
        est = len(text) * UNKNOWN_USD_PER_CHAR
        if price is not None:
            est = len(text) * price[0] / 1000 if "character" in price[1] else len(text) / 12 / 60 * price[0]
        body = {"model": self.model, "input": text, "response_format": "pcm"}
        if self._voice():
            body["voice"] = self._voice()
        p = self.cfg.providers["openrouter"]
        hold = Hold()
        try:
            hold = self.budget.reserve(est, 0.0, "reading a reply aloud")
            client = self._client or httpx.Client(timeout=30)
            with client.stream("POST", expand_url(p["base_url"]).rstrip("/") + "/audio/speech", json=body,
                               headers={"Authorization": f"Bearer {get_secret(p['key_env'])}"}) as r:
                if r.status_code >= 400:
                    r.read()
                    raise_for_status(r.status_code, r.text, "openrouter", r.headers.get("retry-after"))
                kind = r.headers.get("content-type", "")
                rate = re.search(r"rate=(\d+)", kind)
                if "audio/pcm" not in kind:
                    raise ProviderError(f"openrouter: unexpected audio format {kind[:40]!r}", "openrouter")
                # Billed from here on; the reply carries no cost, so the list price is counted.
                hold.settle(est)
                voice.note_use("tts", "openrouter", self.model, {"cost": est} if price is not None else None)
                self._sound(r.iter_bytes(4800), int(rate.group(1)) if rate else 24000)
        except httpx.HTTPError as e:
            hold.settle(est if maybe_billed(e) else 0.0)
            raise ProviderError(f"openrouter: connection failed ({type(e).__name__})", "openrouter") from e
        except ProviderError as e:
            hold.settle(est if maybe_billed(e) else 0.0)
            raise
        finally:
            self._done.set()

    def _sound(self, chunks: Any, rate: int) -> None:
        if self._player is not None:
            self._player(chunks, rate, self._stop)
            return
        import sounddevice as sd  # type: ignore[import-not-found]

        name = str((self.cfg.voice or {}).get("speaker") or "")
        out = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16", device=find_device(name, "output"))
        out.start()
        odd = b""
        for chunk in chunks:
            if self._stop.is_set():
                out.abort()
                break
            data = odd + chunk
            odd = data[len(data) - len(data) % 2:]
            out.write(data[:len(data) - len(data) % 2])
        else:
            out.stop()
        out.close()


class Speaker:
    """Says one thing at a time; saying something new or stop() cuts off what it was saying."""

    def __init__(self, voice_cfg: dict[str, Any] | None = None, *, runner: Any = subprocess.Popen,
                 clock: Any = time.monotonic, cfg: Config | None = None) -> None:
        self._runner, self.clock = runner, clock
        self._proc: Any = None
        self._lock = threading.Lock()
        self._said = ""
        self._until = 0.0          # when what it said stops counting as a possible echo
        self._mac_voices: tuple[str, ...] | None = None
        self.cloud: Any = CloudVoice   # tests replace it
        self.configure(cfg, voice_cfg)

    def configure(self, cfg: Config | None, voice_cfg: dict[str, Any] | None = None) -> None:
        """Use these settings from the next reply on."""
        v = dict((cfg.voice if cfg is not None else voice_cfg) or {})
        self.cfg = cfg
        refs = (cfg.roles.get("tts") if cfg is not None else None) or []
        self.models = [m for p, m in map(split_ref, refs) if p == "openrouter" and cfg is not None and cfg.allows(p)]
        self.model_voice = str(((cfg.slots if cfg is not None else {}).get("tts") or {}).get("voice", "") or "")
        try:
            self.rate = int(v.get("speak_rate", 0) or 0)
        except (TypeError, ValueError):
            self.rate = 0
        self.voice = str(v.get("speak_voice", "") or "")
        self.max_chars = int(v.get("speak_chars") or speech.rules()["max_chars"])

    def available(self) -> bool:
        return command("test", platform=sys.platform) is not None

    @property
    def speaking(self) -> bool:
        p = self._proc
        return p is not None and p.poll() is None

    def say(self, text: str) -> bool:
        """Start saying `text` (cleaned and shortened for speech). False if there is no voice for it."""
        t = speech.clean(text, self.max_chars)
        if not t:
            return False
        if self.cfg is not None and self.models and get_secret(self.cfg.providers["openrouter"].get("key_env")):
            self.stop()
            v = self.cloud(self.cfg, self.models[0], self.model_voice)
            with self._lock:
                self._proc = v
                self._heard_from_now(t)
            threading.Thread(target=self._say_cloud, args=(v, t), name="jester-voice", daemon=True).start()
            return True
        return self._say_system(t)

    def _heard_from_now(self, t: str) -> None:
        self._said = t
        self._until = self.clock() + len(t) / 12 + speech.rules()["echo_after_s"]  # ~12 characters a second

    def _say_cloud(self, v: Any, t: str) -> None:
        """Try your models in order, then the system's voice, unless you interrupted meanwhile."""
        for i, model in enumerate(self.models):
            if i:
                v = self.cloud(self.cfg, model, self.model_voice)
                with self._lock:
                    if self._proc is None:
                        return
                    self._proc = v
            try:
                v.play(t)
                self._watch(v)
                return
            except (ProviderError, BudgetExceeded, OSError, ImportError) as e:
                log.warning("%s couldn't speak: %s", model, redact(str(e))[:200])
            except Exception:  # noqa: BLE001 - PortAudio errors: no speaker, busy device
                log.warning("couldn't play the voice", exc_info=True)
                break
        with self._lock:
            if self._proc is not v:
                return   # stopped, or something newer is being said
        self._say_system(t)

    def _say_system(self, t: str) -> bool:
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
                self._heard_from_now(t)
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
            self._until = min(self._until, self.clock() + speech.rules()["echo_after_s"])   # a moment later all that is heard is you
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass
            if sys.platform.startswith("linux") and shutil.which("spd-say"):
                subprocess.run(["spd-say", "-C"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

    def said(self) -> str:
        """What it is saying or has just said ("": nothing that the microphone could still have in it)."""
        with self._lock:
            return self._said if self.clock() < self._until else ""

    def is_echo(self, heard: str) -> bool:
        """Is this transcript Jester's own voice, picked up by the microphone while (or just after) it spoke?"""
        recent = self.said()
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

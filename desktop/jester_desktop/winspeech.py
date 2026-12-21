"""Hands-free listening with Windows' own speech recognition (Windows 10 and 11).

The same idea as Android's SpeechRecognizer and Google Voice Access: the operating system listens and
hands back finished sentences. Nothing is recorded or uploaded by Jester, there is no per-sentence
cost, and each sentence arrives the moment you stop talking.

It drives Windows.Media.SpeechRecognition (the dictation recognizer) from a small PowerShell helper,
so the app needs no extra Python packages or compiled code. The helper prints one JSON object per
line:

    {"stage": "types"}                     the recognizer's types loaded
    {"stage": "recognizer", "language": "en-IN"}
    {"stage": "listen", ...}               check mode only: one short listen, and how it ended
    {"ready": "en-IN"}                     listening
    {"speech": true}                       someone started talking
    {"quiet": true}                        the sound stopped
    {"text": "...", "confidence": "High", "status": "Success"}   (text "" when the words were unclear)
    {"error": "...", "hresult": "0x..."}   something failed and is being retried
    {"fatal": "...", "privacy": false}     it can't work here: use cloud speech instead

Windows needs "Online speech recognition" turned on (Settings > Privacy & security > Speech) for
dictation. When it's off, the helper reports {"fatal": ..., "privacy": true} and Jester falls back
to cloud speech.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("jester.winspeech")

PRIVACY_SETTINGS = "ms-settings:privacy-speech"
PRIVACY_HINT = ("Windows speech recognition is off. To use it (free and faster), turn on Settings > "
                "Privacy & security > Speech > Online speech recognition. Using cloud speech for now.")

# Kept ASCII-only and compatible with Windows PowerShell 5.1 (no ternaries, no ??, no &&).
SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false } catch {}
$out = [Console]::Out
function Say([hashtable]$h) { $out.WriteLine((ConvertTo-Json -InputObject $h -Compress)); $out.Flush() }
function Inner($e) { while ($e.InnerException -ne $null) { $e = $e.InnerException }; return $e }
function Hex([int]$n) { return ('0x{0:X8}' -f $n) }
function Is-Privacy($e) { return ($e.HResult -eq -2147199735) -or ([string]$e.Message -match 'privacy') }

$check = ($env:JESTER_SPEECH_CHECK -eq '1')
$stopFile = [string]$env:JESTER_SPEECH_STOP
$lang = [string]$env:JESTER_SPEECH_LANGUAGE
[int]$parentId = 0
[void][int]::TryParse([string]$env:JESTER_SPEECH_PARENT, [ref]$parentId)
[int]$endMs = 800
[void][int]::TryParse([string]$env:JESTER_SPEECH_END_MS, [ref]$endMs)

try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Media.SpeechRecognition.SpeechRecognizer, Windows.Media.SpeechRecognition, ContentType = WindowsRuntime]
    $null = [Windows.Media.SpeechRecognition.SpeechRecognitionCompilationResult, Windows.Media.SpeechRecognition, ContentType = WindowsRuntime]
    $null = [Windows.Media.SpeechRecognition.SpeechRecognitionResultStatus, Windows.Media.SpeechRecognition, ContentType = WindowsRuntime]
    $null = [Windows.Media.SpeechRecognition.SpeechRecognitionResult, Windows.Media.SpeechRecognition, ContentType = WindowsRuntime]
    $null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
    $methods = [System.WindowsRuntimeSystemExtensions].GetMethods()
    $asTaskOp = $methods | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
    $asTaskAction = $methods | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
    if ($asTaskOp -eq $null -or $asTaskAction -eq $null) { throw 'AsTask not found' }
} catch {
    $e = Inner $_.Exception
    Say @{ fatal = ("This Windows can't load its speech recognizer: " + $e.Message); stage = 'types'; privacy = $false }
    exit 3
}
Say @{ stage = 'types' }

function Await-Op($op, [Type]$type, [int]$ms) {
    $task = $asTaskOp.MakeGenericMethod($type).Invoke($null, @($op))
    if (-not $task.Wait($ms)) { throw 'timed out' }
    return $task.Result
}
function Await-Action($act, [int]$ms) {
    $task = $asTaskAction.Invoke($null, @($act))
    if (-not $task.Wait($ms)) { throw 'timed out' }
}

try {
    if ($lang) {
        $r = [Windows.Media.SpeechRecognition.SpeechRecognizer]::new([Windows.Globalization.Language]::new($lang))
    } else {
        $r = [Windows.Media.SpeechRecognition.SpeechRecognizer]::new()
    }
    # No constraint added: the recognizer then uses Windows' dictation grammar (free-form speech).
    # (PowerShell can't call Constraints.Add: the list comes back as a bare COM object.)
    $pause = $true
    try { $r.Timeouts.EndSilenceTimeout = [TimeSpan]::FromMilliseconds($endMs) } catch { $pause = $false }
    $language = [string]$r.CurrentLanguage.LanguageTag
    Say @{ stage = 'recognizer'; language = $language; pause = $pause }
} catch {
    $e = Inner $_.Exception
    Say @{ fatal = $e.Message; hresult = (Hex $e.HResult); privacy = (Is-Privacy $e); stage = 'recognizer' }
    exit 4
}

try {
    $comp = Await-Op ($r.CompileConstraintsAsync()) ([Windows.Media.SpeechRecognition.SpeechRecognitionCompilationResult]) 30000
    if ([string]$comp.Status -ne 'Success') {
        Say @{ fatal = ('Windows speech recognition is not available here (' + [string]$comp.Status + ')'); privacy = $false; stage = 'compile' }
        exit 4
    }
} catch {
    $e = Inner $_.Exception
    Say @{ fatal = $e.Message; hresult = (Hex $e.HResult); privacy = (Is-Privacy $e); stage = 'compile' }
    exit 4
}

# Windows PowerShell can't subscribe to WinRT events, so: listen for one sentence, report it, listen
# again (as Android's recogniser and Voice Access do), and watch the recognizer's state meanwhile
# to tell when someone starts and stops talking.
$resultType = [Windows.Media.SpeechRecognition.SpeechRecognitionResult]
$checkedParent = [DateTime]::UtcNow
function Should-Stop {
    if ($stopFile -and (Test-Path -LiteralPath $stopFile)) { return $true }
    if ($parentId -gt 0 -and ([DateTime]::UtcNow - $script:checkedParent).TotalSeconds -ge 2) {
        $script:checkedParent = [DateTime]::UtcNow
        if ((Get-Process -Id $parentId -ErrorAction SilentlyContinue) -eq $null) { return $true }
    }
    return $false
}
function Stop-All {
    try { Await-Action ($r.StopRecognitionAsync()) 2000 } catch {}
    try { $r.Dispose() } catch {}
}
function Listen-Once([int]$maxMs) {
    $script:talking = $false
    $hush = $false
    $task = $asTaskOp.MakeGenericMethod($resultType).Invoke($null, @($r.RecognizeAsync()))
    $began = [DateTime]::UtcNow
    while (-not $task.Wait(50)) {
        $st = [string]$r.State
        if ($st -eq 'SpeechDetected') {
            if (-not $script:talking) { $script:talking = $true; Say @{ speech = $true } }
            $hush = $false
        } elseif ($st -eq 'SoundEnded' -and $script:talking -and -not $hush) { $hush = $true; Say @{ quiet = $true } }
        if (Should-Stop) { Stop-All; exit 0 }
        if ($maxMs -gt 0 -and ([DateTime]::UtcNow - $began).TotalMilliseconds -gt $maxMs) {
            try { Await-Action ($r.StopRecognitionAsync()) 3000 } catch {}
            if (-not $task.Wait(3000)) { throw 'timed out' }
        }
    }
    return $task.Result
}

try { $r.Timeouts.InitialSilenceTimeout = [TimeSpan]::FromSeconds(20) } catch {}

if ($check) {
    # No microphone needed: one short listen shows the whole path works (or why it can't here).
    try {
        $res = Listen-Once 4000
        Say @{ stage = 'listen'; status = [string]$res.Status; text = [string]$res.Text }
    } catch {
        $e = Inner $_.Exception
        Say @{ stage = 'listen'; error = $e.Message; hresult = (Hex $e.HResult); privacy = (Is-Privacy $e) }
    }
    Say @{ ready = $language; check = $true }
    exit 0
}

Say @{ ready = $language }
$fails = 0
$quiet = @('Success', 'TimeoutExceeded', 'UserCanceled', 'PauseLimitExceeded')
while ($true) {
    try {
        $res = Listen-Once 0
        $st = [string]$res.Status
        $text = [string]$res.Text
        if ($st -eq 'Success' -and $text.Trim().Length -gt 0) {
            $fails = 0
            Say @{ text = $text; confidence = [string]$res.Confidence; status = $st }
        } elseif ($script:talking) {
            Say @{ text = ''; confidence = [string]$res.Confidence; status = $st }
        }
        if ($quiet -notcontains $st) {
            $fails += 1
            Say @{ error = ('Windows speech recognition: ' + $st); hresult = '' }
            if ($fails -ge 6) { Say @{ fatal = ('Windows speech recognition keeps failing (' + $st + ')'); privacy = $false; stage = 'listen' }; Stop-All; exit 6 }
            Start-Sleep -Milliseconds ([Math]::Min(8000, 500 * $fails))
        }
    } catch {
        $e = Inner $_.Exception
        if (Is-Privacy $e) { Say @{ fatal = $e.Message; hresult = (Hex $e.HResult); privacy = $true; stage = 'listen' }; Stop-All; exit 4 }
        $fails += 1
        Say @{ error = $e.Message; hresult = (Hex $e.HResult) }
        if ($fails -ge 6) { Say @{ fatal = ('Windows speech recognition keeps failing: ' + $e.Message); privacy = $false; stage = 'listen' }; Stop-All; exit 6 }
        Start-Sleep -Milliseconds ([Math]::Min(8000, 500 * $fails))
    }
    if (Should-Stop) { Stop-All; exit 0 }
}
"""


def powershell() -> str | None:
    """Windows PowerShell 5.1, which every Windows 10 and 11 has (it can load WinRT types)."""
    if sys.platform != "win32":
        return None
    root = os.environ.get("SystemRoot", r"C:\Windows")
    path = Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(path) if path.exists() else shutil.which("powershell.exe")


def available() -> bool:
    return powershell() is not None


def parse_line(line: str) -> dict[str, Any] | None:
    line = line.strip().lstrip("\ufeff")
    if not line.startswith("{"):
        return None
    try:
        obj = json.loads(line)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def script_path() -> Path:
    """The helper is written next to Jester's settings (a file is less alarming to antivirus than an
    encoded command line), named by its content so an update never runs an old copy."""
    from jester_core import paths

    digest = hashlib.sha256(SCRIPT.encode()).hexdigest()[:10]
    try:
        folder = paths.data_dir()
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        folder = Path(tempfile.gettempdir())
    path = folder / f"jester-listen-{digest}.ps1"
    if not path.exists() or path.read_text(encoding="utf-8", errors="replace") != SCRIPT:
        path.write_text(SCRIPT, encoding="utf-8")
    return path


def command(exe: str, script: Path) -> list[str]:
    return [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)]


class WindowsEars:
    """Runs the helper and passes its events (dicts) to on_event, on a reader thread.

    on_event also gets {"exit": code} when the helper ends without being asked to.
    """

    def __init__(self, on_event: Callable[[dict[str, Any]], None], *, language: str = "",
                 pause_s: float = 0.8, check: bool = False) -> None:
        self.on_event = on_event
        self.language = language
        self.end_ms = int(max(300, min(3000, pause_s * 1000)))
        self.check = check
        self.proc: subprocess.Popen[bytes] | None = None
        self._stop_file: Path | None = None
        self._stopping = False
        self.stderr_tail: list[str] = []

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self) -> None:
        exe = powershell()
        if exe is None:
            raise RuntimeError("Windows PowerShell isn't available")
        self._stopping = False
        fd, stop = tempfile.mkstemp(prefix="jester-listen-", suffix=".stop")
        os.close(fd)
        os.unlink(stop)          # the helper stops when this file appears
        self._stop_file = Path(stop)
        env = dict(os.environ)
        env.update({"JESTER_SPEECH_STOP": stop, "JESTER_SPEECH_PARENT": str(os.getpid()),
                    "JESTER_SPEECH_LANGUAGE": self.language, "JESTER_SPEECH_END_MS": str(self.end_ms),
                    "JESTER_SPEECH_CHECK": "1" if self.check else "0"})
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(command(exe, script_path()), stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                     creationflags=flags)
        threading.Thread(target=self._read, args=(self.proc,), name="jester-winspeech", daemon=True).start()
        threading.Thread(target=self._read_err, args=(self.proc,), name="jester-winspeech-err",
                         daemon=True).start()

    def stop(self, wait_s: float = 1.5) -> None:
        proc, self._stopping = self.proc, True
        if proc is None:
            return
        if proc.poll() is None and self._stop_file is not None:
            try:
                self._stop_file.write_text("stop", encoding="utf-8")
            except OSError:
                pass
            try:
                proc.wait(wait_s)
            except subprocess.TimeoutExpired:
                proc.kill()
        if self._stop_file is not None:
            try:
                self._stop_file.unlink()
            except OSError:
                pass
        self.proc = None

    def _read(self, proc: subprocess.Popen[bytes]) -> None:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.decode("utf-8", errors="replace")
            event = parse_line(line)
            if event is None:
                if line.strip():
                    log.debug("speech helper: %s", line.strip()[:200])
                continue
            try:
                self.on_event(event)
            except Exception:  # noqa: BLE001 - a bad handler must not kill the reader
                log.exception("speech event handler failed")
        code = proc.wait()
        if not self._stopping and proc is self.proc:
            if self.stderr_tail:
                log.warning("speech helper ended (%s): %s", code, " | ".join(self.stderr_tail[-3:])[:400])
            self.on_event({"exit": code})

    def _read_err(self, proc: subprocess.Popen[bytes]) -> None:
        assert proc.stderr is not None
        for raw in proc.stderr:
            text = raw.decode("utf-8", errors="replace").strip()
            if text and not text.startswith("#< CLIXML"):
                self.stderr_tail = (self.stderr_tail + [text])[-10:]


def check(timeout_s: float = 45.0) -> list[dict[str, Any]]:
    """Start the helper in check mode (load the recognizer, compile dictation, don't open the
    microphone) and return its events. Used by the self-test and the Windows CI."""
    events: list[dict[str, Any]] = []
    done = threading.Event()

    def got(e: dict[str, Any]) -> None:
        events.append(e)
        if "ready" in e or "fatal" in e or "exit" in e:
            done.set()

    ears = WindowsEars(got, check=True)
    ears.start()
    done.wait(timeout_s)
    deadline = time.monotonic() + 3
    while ears.alive and time.monotonic() < deadline:
        time.sleep(0.05)
    ears.stop(0.5)
    if any("ready" in e or "fatal" in e for e in events):
        events = [e for e in events if "exit" not in e]   # it ends by itself after either
    if not events and ears.stderr_tail:
        events.append({"stderr": " | ".join(ears.stderr_tail[-5:])})
    return events

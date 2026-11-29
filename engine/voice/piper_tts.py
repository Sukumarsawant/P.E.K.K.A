"""Piper TTS for P.E.K.K.A (Jarvis-style persistent synth + pipelined sentence playback + Windows SAPI warm worker).

Keeps one `piper.exe` OR one persistent PowerShell `System.Speech` worker alive so only
the first sentence pays startup overhead. Synthesizes sentence N+1 while sentence N plays
on an open `sounddevice.RawOutputStream` for minimal latency between sentences.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
import io
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import wave
from typing import Any

SENTENCE_SILENCE = "0.1"
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class PiperSpeechResult:
    spoken: bool
    sentences: int
    audio_base64: str | None
    audio_format: str = "wav"
    error: str | None = None
    wav_paths: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "spoken": self.spoken,
            "sentences": self.sentences,
            "audio_base64": self.audio_base64,
            "audio_format": self.audio_format,
            "error": self.error,
            "wav_paths": list(self.wav_paths),
        }


def sentences(text: str) -> list[str]:
    """Split into sentences; keep very short ones with next; supports Hindi danda."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?…।])\s+|\n+", text) if p.strip()]
    out: list[str] = []
    for p in parts:
        if out and len(out[-1]) < 25:
            out[-1] = f"{out[-1]} {p}"
        else:
            out.append(p)
    return out


def _combine_wavs(wavs: list[bytes]) -> bytes:
    """Concatenate WAV files (same params) into one WAV."""
    if len(wavs) == 1:
        return wavs[0]
    out = io.BytesIO()
    params = None
    frames: list[bytes] = []
    for data in wavs:
        with wave.open(io.BytesIO(data), "rb") as w:
            if params is None:
                params = w.getparams()
            frames.append(w.readframes(w.getnframes()))
    with wave.open(out, "wb") as w:
        assert params is not None
        w.setparams(params)
        for f in frames:
            w.writeframes(f)
    return out.getvalue()


def _discover_piper() -> tuple[str, str]:
    """Find piper.exe and a .onnx voice model in env, engine/.cache/piper, or %LOCALAPPDATA%/JARVIS/voice."""
    exe = os.getenv("PEKKA_PIPER_EXE", "").strip()
    model = os.getenv("PEKKA_PIPER_MODEL", "").strip()
    roots = [
        Path(__file__).resolve().parent.parent / ".cache" / "piper",
        Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "JARVIS" / "voice",
    ]
    if not exe:
        for root in roots:
            if root.is_dir():
                hit = next(root.rglob("piper.exe"), None)
                if hit and hit.is_file():
                    exe = str(hit)
                    break
    if not model:
        for root in roots:
            if root.is_dir():
                hit = next((p for p in sorted(root.rglob("*.onnx")) if p.with_name(p.name + ".json").is_file()), None)
                if hit:
                    model = str(hit)
                    break
    return exe, model


class _PersistentPiper:
    """One long-running piper.exe: a line of text in, the path of its WAV out (Jarvis-style)."""

    def __init__(self, exe: str, model: str, sentence_silence: str = SENTENCE_SILENCE) -> None:
        self.exe = exe
        self.model = model
        self.sentence_silence = sentence_silence
        self.dir = Path(tempfile.mkdtemp(prefix="pekka-tts-"))
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()

    def _start(self) -> subprocess.Popen:
        if self.proc is None or self.proc.poll() is not None:
            self.proc = subprocess.Popen(
                [self.exe, "--model", self.model, "--output_dir", str(self.dir), "--sentence_silence", self.sentence_silence],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                cwd=str(Path(self.exe).parent),
                creationflags=_CREATE_NO_WINDOW,
            )
        return self.proc

    def synth(self, text: str) -> bytes | None:
        line = re.sub(r"\s+", " ", text).strip()
        if not line:
            return None
        with self.lock:
            for _ in range(2):
                p = self._start()
                try:
                    assert p.stdin is not None and p.stdout is not None
                    p.stdin.write(line + "\n")
                    p.stdin.flush()
                    out = p.stdout.readline().strip()
                except (OSError, ValueError):
                    out = ""
                if out and Path(out).is_file():
                    path = Path(out)
                    try:
                        return path.read_bytes()
                    finally:
                        path.unlink(missing_ok=True)
                self.close()
        return None

    def close(self) -> None:
        if self.proc is not None:
            try:
                self.proc.kill()
            except OSError:
                pass
        self.proc = None


class _PersistentSapi:
    """One long-running PowerShell System.Speech synthesizer so Windows SAPI stays warm across turns."""

    def __init__(self, ps_exe: str) -> None:
        self.ps_exe = ps_exe
        self.dir = Path(tempfile.mkdtemp(prefix="pekka-sapi-"))
        self.script = self.dir / "worker.ps1"
        self.script.write_text(
            "$ErrorActionPreference = 'Stop'\n"
            "Add-Type -AssemblyName System.Speech\n"
            "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
            "$installedVoices = @(); try { $installedVoices = @($synth.GetInstalledVoices()) } catch { }\n"
            "$voiceNames = @($installedVoices | ForEach-Object { $_.VoiceInfo.Name })\n"
            "$preferredVoice = $env:PEKKA_SAPI_VOICE\n"
            "if (-not $preferredVoice) { $preferredVoice = @('Microsoft Guy Online (Natural) - English (United States)', 'Microsoft David Desktop') | Where-Object { $voiceNames -contains $_ } | Select-Object -First 1 }\n"
            "if (-not $preferredVoice) { $preferredVoice = $installedVoices | Where-Object { $_.VoiceInfo.Culture.Name -match '^en(-|$)' -and $_.VoiceInfo.Gender -eq 'Male' } | Select-Object -First 1 | ForEach-Object { $_.VoiceInfo.Name } }\n"
            "if ($preferredVoice -and $voiceNames -contains $preferredVoice) { $synth.SelectVoice($preferredVoice) }\n"
            "$rate = 0; if ([int]::TryParse($env:PEKKA_SAPI_RATE, [ref]$rate)) { $rate = [Math]::Max(-10, [Math]::Min(10, $rate)) }; $synth.Rate = $rate\n"
            "$synth.Volume = 100\n"
            "$idx = 0\n"
            "while ($null -ne ($line = [Console]::In.ReadLine())) {\n"
            "  if (-not $line) { continue }\n"
            "  $idx++\n"
            "  $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($line))\n"
            "  $out = Join-Path $args[0] (\"s_{0}.wav\" -f $idx)\n"
            "  $synth.SetOutputToWaveFile($out)\n"
            "  $ssmlText = [System.Security.SecurityElement]::Escape($text)\n"
            "  $language = 'en-US'; try { if ($synth.Voice.Culture.Name) { $language = $synth.Voice.Culture.Name } } catch { }\n"
            "  $ssml = \"<speak version='1.0' xml:lang='$language'><prosody rate='-5%'>$ssmlText</prosody></speak>\"\n"
            "  try { $synth.SpeakSsml($ssml) } catch { $synth.Speak($text) }\n"
            "  $synth.SetOutputToNull()\n"
            "  [Console]::Out.WriteLine($out)\n"
            "  [Console]::Out.Flush()\n"
            "}\n",
            encoding="utf-8",
        )
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()

    def _start(self) -> subprocess.Popen:
        if self.proc is None or self.proc.poll() is not None:
            self.proc = subprocess.Popen(
                [self.ps_exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(self.script), str(self.dir)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="ascii",
                creationflags=_CREATE_NO_WINDOW,
            )
        return self.proc

    def synth(self, text: str) -> bytes | None:
        line = re.sub(r"\s+", " ", text).strip()
        if not line:
            return None
        b64 = base64.b64encode(line.encode("utf-8")).decode("ascii")
        with self.lock:
            for _ in range(2):
                p = self._start()
                try:
                    assert p.stdin is not None and p.stdout is not None
                    p.stdin.write(b64 + "\n")
                    p.stdin.flush()
                    out = p.stdout.readline().strip()
                except (OSError, ValueError):
                    out = ""
                if out and Path(out).is_file():
                    path = Path(out)
                    try:
                        return path.read_bytes()
                    finally:
                        path.unlink(missing_ok=True)
                self.close()
        return None

    def close(self) -> None:
        if self.proc is not None:
            try:
                self.proc.kill()
            except OSError:
                pass
        self.proc = None


class PiperTTS:
    """Jarvis-style persistent & pipelined TTS with optional local sounddevice playback + stop()."""

    def __init__(
        self,
        exe: str | None = None,
        model: str | None = None,
        sentence_silence: str | None = None,
    ) -> None:
        disc_exe, disc_model = _discover_piper()
        self.exe = exe or disc_exe
        self.model = model or disc_model
        self.system_speech_exe = (
            shutil.which("powershell.exe") or shutil.which("powershell")
        ) if os.name == "nt" else None
        self.sentence_silence = sentence_silence or os.getenv("PEKKA_PIPER_SENTENCE_SILENCE") or SENTENCE_SILENCE
        self._piper: _PersistentPiper | None = None
        self._sapi: _PersistentSapi | None = None
        self._stop_event = threading.Event()

    @property
    def available(self) -> bool:
        piper_available = bool(self.exe) and Path(self.exe).is_file() and bool(self.model) and Path(self.model).is_file()
        return piper_available or bool(self.system_speech_exe)

    @property
    def backend(self) -> str | None:
        if self.exe and Path(self.exe).is_file() and self.model and Path(self.model).is_file():
            return "piper"
        return "windows_sapi" if self.system_speech_exe else None

    def stop(self) -> None:
        """Stop any ongoing local speaker playback immediately (barge-in)."""
        self._stop_event.set()

    def close(self) -> None:
        self.stop()
        if self._piper is not None:
            self._piper.close()
            self._piper = None
        if self._sapi is not None:
            self._sapi.close()
            self._sapi = None

    def _get_worker(self) -> _PersistentPiper | _PersistentSapi | None:
        if self.backend == "piper":
            if self._piper is None or self._piper.exe != self.exe or self._piper.model != self.model:
                if self._piper is not None:
                    self._piper.close()
                self._piper = _PersistentPiper(self.exe, self.model, self.sentence_silence)
            return self._piper
        if self.system_speech_exe:
            if self._sapi is None:
                self._sapi = _PersistentSapi(self.system_speech_exe)
            return self._sapi
        return None

    def warm(self) -> None:
        """Warm TTS worker at startup so the first spoken sentence has no cold start."""
        try:
            worker = self._get_worker()
            if worker is not None:
                worker.synth("Ready.")
        except Exception:  # noqa: BLE001
            pass

    def _synth_and_optionally_play(self, parts: list[str], play_local: bool) -> list[bytes]:
        worker = self._get_worker()
        if worker is None:
            return []

        if not play_local:
            out: list[bytes] = []
            for p in parts:
                if self._stop_event.is_set():
                    break
                wav = worker.synth(p)
                if wav:
                    out.append(wav)
            return out

        # Producer-consumer pipeline: synthesize sentence N+1 while sentence N plays on one open audio stream.
        audio_q: queue.Queue[bytes | None] = queue.Queue()
        wavs: list[bytes] = []

        def _producer() -> None:
            try:
                for p in parts:
                    if self._stop_event.is_set():
                        break
                    wav = worker.synth(p)
                    if wav:
                        wavs.append(wav)
                        audio_q.put(wav)
            finally:
                audio_q.put(None)

        prod = threading.Thread(target=_producer, daemon=True)
        prod.start()

        try:
            import sounddevice as sd
        except Exception:  # noqa: BLE001
            prod.join()
            return wavs

        stream = None
        stream_rate = 0
        try:
            while True:
                wav = audio_q.get()
                if wav is None or self._stop_event.is_set():
                    break
                with wave.open(io.BytesIO(wav), "rb") as w:
                    rate = w.getframerate()
                    pcm = w.readframes(w.getnframes())
                if stream is None or rate != stream_rate:
                    if stream is not None:
                        stream.close()
                    stream = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16", latency="high")
                    stream.start()
                    stream_rate = rate
                step = int(rate * 0.05) * 2
                for i in range(0, len(pcm), step):
                    if self._stop_event.is_set():
                        stream.abort()
                        break
                    stream.write(pcm[i : i + step])
        finally:
            if stream is not None:
                try:
                    stream.close()
                except Exception:  # noqa: BLE001
                    pass
            prod.join(timeout=2.0)
        return wavs

    async def speak(self, text: str, *, play_local: bool = False) -> PiperSpeechResult:
        parts = sentences(text)
        if not parts:
            return PiperSpeechResult(spoken=False, sentences=0, audio_base64=None, error="empty text")
        if not self.available:
            return PiperSpeechResult(
                spoken=False,
                sentences=len(parts),
                audio_base64=None,
                error="No TTS backend available.",
            )
        self._stop_event.clear()
        wavs = await asyncio.to_thread(self._synth_and_optionally_play, parts, play_local)
        if not wavs:
            return PiperSpeechResult(spoken=False, sentences=len(parts), audio_base64=None, error="TTS did not produce speech")
        combined = _combine_wavs(wavs)
        audio_base64 = base64.b64encode(combined).decode("ascii")
        return PiperSpeechResult(
            spoken=len(wavs) == len(parts),
            sentences=len(parts),
            audio_base64=audio_base64,
            error=None if len(wavs) == len(parts) else f"TTS produced {len(wavs)}/{len(parts)} sentences",
        )

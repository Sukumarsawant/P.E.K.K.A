"""Jarvis-adapted Gemini Live bidirectional voice session for P.E.K.K.A.

Streams 16 kHz PCM from the local microphone directly to Gemini Live and plays 24 kHz PCM
audio replies back in real time over sounddevice, with full desktop tool execution,
spoken safety confirmations, barge-in stop, and automatic offline fallback.
"""

from __future__ import annotations

import asyncio
import logging
import os
import queue
import re
import threading
import time
from typing import Any, Awaitable, Callable

logger = logging.getLogger("pekka.live")

MODELS = ("gemini-2.5-flash-native-audio-latest", "gemini-3.1-flash-live-preview", "gemini-3.8-live")
VOICE = "Charon"
MIC_RATE = 16000
MIC_FRAME = 640  # 40 ms
SPEAKER_RATE = 24000
BYTES_PER_S = SPEAKER_RATE * 2
IDLE_S = 18.0
STALL_S = 7.0
_BYE_RE = re.compile(r"\b(that'?s all|that will be all|goodbye|good night|bye pekka|stop listening)\b", re.I)


class LiveVoiceError(RuntimeError):
    pass


class _SlowLine(LiveVoiceError):
    pass


class _LiveSpeaker:
    """Low-latency buffered 24 kHz PCM output stream with instant flush()."""

    def __init__(self) -> None:
        self._q: queue.Queue[bytes] = queue.Queue()
        self._gen = 0
        self._playing_until = 0.0
        self._thread: threading.Thread | None = None

    @property
    def talking(self) -> bool:
        return time.monotonic() < self._playing_until + 0.25

    def play(self, pcm: bytes) -> float:
        now = time.monotonic()
        self._playing_until = max(self._playing_until, now) + len(pcm) / BYTES_PER_S
        self._q.put(pcm)
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        return self._playing_until

    def flush(self) -> None:
        self._gen += 1
        self._playing_until = 0.0
        while True:
            try:
                self._q.get_nowait()
            except queue.Empty:
                break

    def _loop(self) -> None:
        import sounddevice as sd

        stream = None
        gen = self._gen
        try:
            while True:
                try:
                    chunk = self._q.get(timeout=2.5 if stream is not None else None)
                except queue.Empty:
                    if stream is not None:
                        stream.close()
                        stream = None
                    continue
                if gen != self._gen:
                    gen = self._gen
                    if stream is not None:
                        try:
                            stream.abort()
                            stream.close()
                        except Exception:  # noqa: BLE001
                            pass
                        stream = None
                    continue
                if stream is None:
                    stream = sd.RawOutputStream(samplerate=SPEAKER_RATE, channels=1, dtype="int16", latency="high")
                    stream.start()
                stream.write(chunk)
        except Exception:  # noqa: BLE001
            logger.exception("Live speaker loop error")
        finally:
            if stream is not None:
                try:
                    stream.close()
                except Exception:  # noqa: BLE001
                    pass


class LiveVoiceSession:
    """Single-process Jarvis LiveVoice equivalent emitting UI status updates for P.E.K.K.A."""

    def __init__(
        self,
        *,
        api_key_fn: Callable[[], str],
        system_prompt_fn: Callable[[], str],
        tool_schemas: list[dict[str, Any]],
        run_tool: Callable[[str, dict[str, Any], str], Awaitable[dict[str, Any]]],
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
        on_turn: Callable[[str, str], None] | None = None,
        on_slow: Callable[[str], None] | None = None,
    ) -> None:
        self.api_key_fn = api_key_fn
        self.system_prompt_fn = system_prompt_fn
        self.tool_schemas = tool_schemas
        self.run_tool = run_tool
        self.on_event = on_event or (lambda _p, _d: None)
        self.on_turn = on_turn
        self.on_slow = on_slow

        self._speaker = _LiveSpeaker()
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self._mic_stop = threading.Event()
        self._mic_thread: threading.Thread | None = None
        self._mic_q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=100)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._available_models: list[str] | None = None
        self.active_model: str | None = None
        self.last_error: str | None = None

    @property
    def active(self) -> bool:
        return self._task is not None and not self._task.done()

    def status(self) -> dict[str, Any]:
        return {
            "active": self.active,
            "model": self.active_model,
            "last_error": self.last_error,
        }

    async def start(self, *, opening_text: str | None = None) -> dict[str, Any]:
        if self.active:
            return {"live": True, "already": True, "model": self.active_model}
        if not self.api_key_fn():
            raise LiveVoiceError("GEMINI_API_KEY is not configured.")
        self._stop = asyncio.Event()
        self._mic_q = asyncio.Queue(maxsize=100)
        self.last_error = None
        self._loop = asyncio.get_running_loop()
        opened: asyncio.Future[str | None] = self._loop.create_future()
        self._task = asyncio.create_task(self._run(opening_text, opened))
        err = await opened
        if err:
            raise LiveVoiceError(err)
        return {"live": True, "model": self.active_model}

    async def stop(self) -> dict[str, Any]:
        self._stop.set()
        self._mic_stop.set()
        self._speaker.flush()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=3.0)
            except Exception:  # noqa: BLE001
                self._task.cancel()
        self.on_event("idle", {"transcript": "", "response_text": ""})
        return {"live": False}

    def barge(self) -> None:
        self._speaker.flush()

    def _start_mic(self) -> None:
        if self._mic_thread is not None and self._mic_thread.is_alive():
            return
        self._mic_stop.clear()

        def _capture() -> None:
            import sounddevice as sd

            try:
                with sd.RawInputStream(samplerate=MIC_RATE, channels=1, dtype="int16", blocksize=MIC_FRAME) as mic:
                    while not self._mic_stop.is_set() and not self._stop.is_set():
                        data, _ = mic.read(MIC_FRAME)
                        chunk = bytes(len(data)) if self._speaker.talking else bytes(data)
                        if self._loop is not None and not self._loop.is_closed():
                            def _put(b: bytes = chunk) -> None:
                                if self._mic_q.full():
                                    try:
                                        self._mic_q.get_nowait()
                                    except asyncio.QueueEmpty:
                                        pass
                                self._mic_q.put_nowait(b)

                            self._loop.call_soon_threadsafe(_put)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Live mic capture failed: %s", exc)

        self._mic_thread = threading.Thread(target=_capture, daemon=True)
        self._mic_thread.start()

    def _candidate_models(self, client: Any) -> list[str]:
        if self._available_models is None:
            try:
                names = {(m.name or "").removeprefix("models/") for m in client.models.list()}
                self._available_models = [m for m in MODELS if m in names] or list(MODELS)
            except Exception:  # noqa: BLE001
                self._available_models = list(MODELS)
        return self._available_models

    def _build_config(self, types: Any, *, voice: bool = True, steady: bool = True) -> Any:
        decls = [
            types.FunctionDeclaration(name=t["name"], description=t["description"], parameters_json_schema=t["parameters"])
            for t in self.tool_schemas
        ]
        kw: dict[str, Any] = {
            "response_modalities": ["AUDIO"],
            "system_instruction": self.system_prompt_fn(),
            "tools": [types.Tool(function_declarations=decls)],
            "input_audio_transcription": types.AudioTranscriptionConfig(),
            "output_audio_transcription": types.AudioTranscriptionConfig(),
        }
        if steady:
            kw["realtime_input_config"] = types.RealtimeInputConfig(
                activity_handling=types.ActivityHandling.NO_INTERRUPTION
            )
        if voice:
            kw["speech_config"] = types.SpeechConfig(
                voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=VOICE))
            )
        return types.LiveConnectConfig(**kw)

    async def _run(self, opening_text: str | None, opened: asyncio.Future[str | None]) -> None:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.api_key_fn(), http_options={"api_version": "v1beta"})
        cm = session = None
        last_err: Exception | None = None
        for model in self._candidate_models(client):
            for voice, steady in ((True, True), (True, False), (False, False)):
                try:
                    cm = client.aio.live.connect(model=model, config=self._build_config(types, voice=voice, steady=steady))
                    session = await asyncio.wait_for(cm.__aenter__(), timeout=15.0)
                    self.active_model = model
                    break
                except Exception as exc:  # noqa: BLE001
                    last_err = exc
                    cm = None
            if session is not None:
                break

        if session is None or cm is None:
            msg = str(last_err or "Could not connect Gemini Live.")
            self.last_error = msg
            if not opened.done():
                opened.set_result(msg)
            return

        if not opened.done():
            opened.set_result(None)

        self._start_mic()
        self.on_event("listening", {"transcript": "Live voice active..."})
        state = {"user": "", "reply": "", "last": time.monotonic(), "bye": False, "heard_at": time.monotonic(), "done": True}

        try:
            if opening_text:
                await session.send_realtime_input(text=opening_text)

            async def _send() -> None:
                while not self._stop.is_set():
                    chunk = await self._mic_q.get()
                    await session.send_realtime_input(audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000"))

            async def _receive() -> None:
                while not self._stop.is_set():
                    async for msg in session.receive():
                        state["heard_at"] = time.monotonic()
                        if msg.tool_call:
                            responses = []
                            for fc in msg.tool_call.function_calls or []:
                                self.on_event("processing", {"transcript": f"Running {fc.name}..."})
                                out = await self.run_tool(fc.name or "", dict(fc.args or {}), state["user"])
                                responses.append(types.FunctionResponse(id=fc.id, name=fc.name, response=out))
                            await session.send_tool_response(function_responses=responses)
                            state["last"] = time.monotonic()
                        sc = msg.server_content
                        if not sc:
                            continue
                        if sc.interrupted:
                            self._speaker.flush()
                        if sc.input_transcription and sc.input_transcription.text:
                            state["user"] += sc.input_transcription.text
                            state["last"] = time.monotonic()
                            self.on_event("listening", {"transcript": state["user"].strip()})
                        if sc.output_transcription and sc.output_transcription.text:
                            state["reply"] += sc.output_transcription.text
                            state["done"] = False
                            self.on_event("success", {"transcript": state["user"].strip(), "response_text": state["reply"].strip()})
                        if sc.model_turn:
                            for part in sc.model_turn.parts or []:
                                if part.inline_data and part.inline_data.data:
                                    self._speaker.play(part.inline_data.data)
                                    state["last"] = time.monotonic()
                                    state["done"] = False
                        if sc.turn_complete:
                            state["done"] = True
                            user_t = state["user"].strip()
                            reply_t = state["reply"].strip()
                            if self.on_turn and (user_t or reply_t):
                                self.on_turn(user_t, reply_t)
                            if _BYE_RE.search(user_t):
                                state["bye"] = True
                            state["user"] = ""
                            state["reply"] = ""

            async def _watch() -> None:
                while not self._stop.is_set():
                    await asyncio.sleep(0.5)
                    now = time.monotonic()
                    if state["bye"] and not self._speaker.talking:
                        return
                    if not state["done"] and state["reply"] and now - state["heard_at"] > STALL_S:
                        raise _SlowLine("Gemini Live stalled mid-reply")
                    if not self._speaker.talking and state["done"] and now - state["last"] > IDLE_S:
                        return

            tasks = [asyncio.create_task(_send()), asyncio.create_task(_receive()), asyncio.create_task(_watch())]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in tasks:
                t.cancel()
            err = next((t.exception() for t in done if not t.cancelled() and t.exception()), None)
            if err is not None:
                raise err
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            logger.warning("Live voice session ended (%s)", exc)
            self.on_event("error", {"error": str(exc)})
            if self.on_slow and isinstance(exc, (_SlowLine, OSError, TimeoutError)):
                self.on_slow(str(exc))
        finally:
            self._mic_stop.set()
            try:
                await cm.__aexit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass
            self.active_model = None
            self.on_event("idle", {"transcript": "", "response_text": ""})

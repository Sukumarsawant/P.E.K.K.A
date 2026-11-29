# Architecture and Offline Boundaries

P.E.K.K.A separates desktop presentation (Next.js + Tauri) from local AI, speech, vision, and OS control (FastAPI in `engine/`). No component calls remote LLM, telemetry, or cloud speech APIs at runtime.

## End-to-End Request Flow

1. **Audio Capture (`hooks/useVoiceRecorder.js` or `engine/voice/listener.py`)**:
   - **Click-to-talk (default):** Captures mic input via `MediaRecorder`, detects speech silence for auto-submit, and posts audio to `POST /api/voice/agent`.
   - **Continuous mode (`PEKKA_CONTINUOUS_LISTEN=true`):** Streams 16 kHz mono int16 PCM via `sounddevice` into `WakeWord` (openWakeWord ONNX when present) + `SpeechGate`.
2. **Offline Speech-to-Text (`engine/speech/stt_service.py`)**:
   - Primary engine: `ParakeetService` (`sherpa-onnx` int8 transducer).
   - Fallback / non-English engine: `WhisperService` (`faster-whisper` `base` int8 on CPU).
3. **Intent Resolution (`engine/voice/intent.py` + `engine/voice/local_llm.py`)**:
   - Explicit screen-read commands route straight to `pekka_ocr`.
   - Deterministic fast-path rules match direct desktop actions (`open_folder`, `open_app`, `find_files`, `system_status`, `media`, `window_control`, `click`, `type`, `screenshot`) and safety blocks in under 1 ms.
   - Open-ended queries and multi-step planning route to the local Ollama endpoint (`127.0.0.1:11434/v1`, pooled via `httpx.AsyncClient`), degrading back to rule fallback if Ollama is stopped.
4. **Safety & Permissions (`engine/voice/permissions.py`)**:
   - Classifies every tool call by capability and enforces two-turn voice confirmation (`"Yes, go ahead"` / `"Cancel"`).
5. **Execution (`engine/vision/`)**:
   - `uia.py`: Windows UI Automation control lookup/invoke, window management (`list_windows`, `window_control`, `wait_for_window`), and Explorer folder/file selection.
   - `service.py`: MSS screen capture, RapidOCR reading-order text extraction, click-by-text (UIA first, OCR fallback), and before/after visual `snapshot()` diffing.
   - `desktop_actions.py` & `docs.py`: Start Menu app lookup (`Get-StartApps`), file search, clipboard, media keys, `psutil` system telemetry, and local PDF/DOCX/XLSX/PPTX/image reading.
6. **Speech Output (`engine/voice/piper_tts.py`)**:
   - Uses a persistent `piper.exe` worker (with pipelined sentence synthesis/playback) when Piper assets exist, or a warm persistent Windows `System.Speech` worker otherwise.

# P.E.K.K.A

<img width="562" height="215" alt="P.E.K.K.A Banner" src="https://github.com/user-attachments/assets/628b21dd-a763-4777-88da-58d00a7c046c" />

100% offline voice-to-action desktop controller built with Next.js, React, Tailwind CSS, Tauri 2, and a local FastAPI engine. Users control apps, folders, documents, and on-screen controls by voice without sending audio or screen captures to external cloud services.

Voice transcription runs locally through NVIDIA Parakeet (`sherpa-onnx`) with Faster-Whisper as a local fallback. Intent resolution combines fast deterministic command rules with an optional local Ollama runtime (`llama3.2`), executes Windows UI Automation / RapidOCR / desktop actions through a capability permission gate, and speaks back via local Piper TTS or Windows System.Speech.

## Demo

[![Watch P.E.K.K.A Demo on YouTube](https://img.youtube.com/vi/5EtpCm2k6vY/hqdefault.jpg)](https://youtu.be/5EtpCm2k6vY)

- **YouTube Demo:** [Watch P.E.K.K.A Demo on YouTube](https://youtu.be/5EtpCm2k6vY)
- **Local Demo Video (`25.7 MB`):** [`docs/assets/pekka-demo.mp4`](docs/assets/pekka-demo.mp4)

### Screenshots

<img width="956" height="500" alt="P.E.K.K.A Desktop Pill Overview" src="https://github.com/user-attachments/assets/cca61cbf-f8aa-46f7-8da6-353b2b6cdc44" />

<img width="952" height="502" alt="P.E.K.K.A Voice Action Execution" src="https://github.com/user-attachments/assets/f7a3b100-6f6e-47ee-abfd-30b0c6dcf9c9" />

## Local setup

Prerequisites: **Node.js 20+**, **npm / pnpm**, **Rust & Cargo** (for Tauri 2), **Python 3.11+**, and **Ollama** (`llama3.2`) for open-ended offline reasoning. First-time dependency and model downloads require internet access; once installed, runtime operation is completely offline.

### One-command launch (Windows)

```bat
run.bat
```

`run.bat` checks toolchains, installs missing frontend or Python dependencies, ensures `ollama` and `llama3.2` are available (falling back cleanly to deterministic offline rules if Ollama is unavailable), refreshes any stale backend process on port `8000`, waits for local STT readiness, and launches the P.E.K.K.A Tauri floating window.

### Manual setup

```powershell
npm ci
copy .env.example .env.local
copy engine\.env.example engine\.env
py -3 -m venv engine\.venv
engine\.venv\Scripts\python.exe -m pip install -r engine\requirements.txt
```

Start the offline backend and desktop window separately if preferred:

```powershell
# Terminal 1: FastAPI offline voice engine
engine\.venv\Scripts\python.exe -m uvicorn --app-dir . engine.main:app --host 127.0.0.1 --port 8000

# Terminal 2: Tauri floating overlay (or `npm run dev` for browser preview at http://localhost:3000)
npm exec -- tauri dev
```

P.E.K.K.A defaults to click-to-talk with automatic end-of-speech submission when you pause. Set `PEKKA_CONTINUOUS_LISTEN=true` in `engine\.env` to enable hands-free `"Hey P.E.K.K.A"` wake listening. Without Ollama running, deterministic offline intent rules still handle core desktop, screen-reading, file, and system actions instead of failing at import or runtime.

## Configuration

| Variable | Purpose |
| --- | --- |
| `NEXT_PUBLIC_SPEECH_API_URL` | Browser/Tauri URL for the local engine (defaults to `http://127.0.0.1:8000`) |
| `PEKKA_ENGINE_HOST` | Bind host for FastAPI backend (`127.0.0.1`) |
| `PEKKA_ENGINE_PORT` | Bind port for FastAPI backend (`8000`) |
| `PEKKA_CONTINUOUS_LISTEN` | Enable background mic wake listening (`true` / `false`, default `false`) |
| `PEKKA_LLM_BASE_URL` | Loopback OpenAI-compatible local LLM endpoint (`http://127.0.0.1:11434/v1`) |
| `PEKKA_LLM_MODEL` | Local Ollama model tag (default `llama3.2`) |
| `PEKKA_LLM_DISABLE` | Set `true` to skip Ollama calls and run strictly deterministic rules |
| `PEKKA_LLM_TIMEOUT` | Local LLM request timeout in seconds (`25`) |
| `PEKKA_FULL_CONTROL` | Allow standard file, command, app-close, and window-close actions without prompting (`true`) |
| `PEKKA_PERMISSIONS` | JSON per-capability overrides (`allow` / `ask` / `block`), see [permissions doc](docs/permissions.md) |
| `PEKKA_PARAKEET_MODEL` | Override Parakeet model folder or archive path |
| `PEKKA_PARAKEET_OFFLINE_ONLY` | Disallow network fetch for Parakeet weights (`true` enforces cached-only) |
| `PEKKA_WHISPER_OFFLINE_ONLY` | Disallow network fetch for Faster-Whisper weights (`true` default) |
| `PEKKA_PIPER_EXE` | Optional path to local `piper.exe` binary |
| `PEKKA_PIPER_MODEL` | Optional path to local Piper `.onnx` voice model |
| `PEKKA_SAPI_VOICE` | Optional Windows System.Speech voice name fallback |
| `PEKKA_SAPI_RATE` | Windows System.Speech rate (`-10` to `10`) |

All model weights are cached locally under `engine\.cache\` (or shared read-only from `%LOCALAPPDATA%\JARVIS\voice` if already downloaded). Never commit `.env` or `.env.local` files.

## Verification

```powershell
npm run lint
npm test
npm run build
npm run test:engine
.\run.bat --check
.\smoke_test.ps1
```

`npm run test:engine` executes the local unit and FastAPI `TestClient` suite without external network calls. `smoke_test.ps1` verifies live HTTP endpoints (`/health`, `/api/screen`, `/api/ocr`, `/api/act`) against a running backend on `127.0.0.1:8000`. See [`docs/testing.md`](docs/testing.md) for current verification scope and limits.

## Feature boundaries

- All runtime speech recognition, OCR, UI Automation, document parsing, memory storage (`engine\.cache\memory.db`), LLM calls, and TTS run locally on your machine; no external AI API keys or cloud speech endpoints are used.
- Consequential UI targets (`Send`, `Pay`, `Buy`, `Delete`, `Submit`, `Post`, `Confirm`, `Install`, `Sign out`) and locked system capabilities (`power`, `system_changes`, `install_software`) require explicit confirmation (`"Yes, go ahead"` / `"Cancel"`).
- Password, OTP, UPI, and card fields matching `SECRET_FIELD` are refused in code regardless of `PEKKA_FULL_CONTROL` or `PEKKA_PERMISSIONS`.
- Screen actions and Windows UI Automation (`engine/vision/uia.py`) target Windows 10/11 desktop environments; browser-tab automation, external messaging APIs, and remote sync are intentionally out of scope.
- Session memory tracks recent conversation turns and key-value facts in local SQLite (`engine\.cache\memory.db`) bounded per turn, without cloud telemetry.

## Documentation

- [Architecture and offline pipeline](docs/architecture.md)
- [Permissions and safety boundaries](docs/permissions.md)
- [Testing and verification guide](docs/testing.md)

## Contributors

- [Sukumar Sawant](https://github.com/sukumarsawant)
- [Rohit Soneji](https://github.com/SwiftByte6)
- [Ankush Kapoor](https://github.com/AnkushKapoor)

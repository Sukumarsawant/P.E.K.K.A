# Testing and Verification Guide

## 1. Automated Verification Commands

Run these checks from the repository root (`P.E.K.K.A`):

```powershell
# Frontend lint, unit tests, and static production build (zero external network fetches)
npm run lint
npm test
npm run build

# Offline backend unit & FastAPI TestClient suite
npm run test:engine

# Launcher prerequisite and environment sanity check (no server/UI launch)
.\run.bat --check
```

## 2. Live Runtime Smoke Tests

Start the backend (`run.bat` or `uvicorn engine.main:app --host 127.0.0.1 --port 8000`) and run:

```powershell
.\smoke_test.ps1
```

`smoke_test.ps1` verifies:
- `GET /health` returns `"ready": true`
- `GET /api/screen` returns non-empty base64 PNG screenshot dimensions
- `POST /api/ocr` extracts OCR items from the current desktop
- `POST /api/act` moves the pointer cleanly

## 3. Evidence & Scope Limits

- `npm run test:engine` isolates pipeline/route tests with a lightweight stub STT object and temporary SQLite `memory.db` / files so CI or pre-push checks stay fast and non-destructive.
- Full end-to-end Parakeet transcription accuracy, hardware microphone streams (`sounddevice`), and live Windows UIA focus interactions depend on local Windows desktop hardware and audio permissions.
- Tauri desktop packaging (`tauri dev` / `tauri build`) requires Rust/Cargo and WebView2 on Windows.

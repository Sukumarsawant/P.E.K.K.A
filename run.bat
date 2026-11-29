@echo off
setlocal EnableExtensions EnableDelayedExpansion
title P.E.K.K.A - 100%% Offline Voice-to-Action Launcher

cd /d "%~dp0"
set "ROOT=%CD%"
set "CHECK_MODE=0"
if /i "%~1"=="--check" set "CHECK_MODE=1"

echo.
echo =========================================================
echo   P.E.K.K.A - 100%% Offline Voice-to-Action Controller
echo   All-in-One Setup, Dependency Check and Desktop Launcher
echo =========================================================
echo.

REM --- 1) Check PATH and prerequisites ---
echo [1/6] Checking PATH and prerequisites...
where cargo >nul 2>&1
if errorlevel 1 if exist "%USERPROFILE%\.cargo\bin\cargo.exe" set "PATH=%USERPROFILE%\.cargo\bin;%PATH%"
where pnpm >nul 2>&1
if errorlevel 1 if exist "%USERPROFILE%\AppData\Local\pnpm\pnpm.exe" set "PATH=%USERPROFILE%\AppData\Local\pnpm;%PATH%"
where pnpm >nul 2>&1
if errorlevel 1 if exist "%APPDATA%\npm\pnpm.cmd" set "PATH=%APPDATA%\npm;%PATH%"
where node >nul 2>&1
if errorlevel 1 if exist "%ProgramFiles%\nodejs\node.exe" set "PATH=%ProgramFiles%\nodejs;%PATH%"

where node >nul 2>&1
if errorlevel 1 goto :ERR_NODE
where cargo >nul 2>&1
if errorlevel 1 goto :ERR_CARGO

set "RUNNER=npm"
where pnpm >nul 2>&1
if not errorlevel 1 set "RUNNER=pnpm"

REM --- 2) Frontend dependencies ---
echo [2/6] Checking frontend dependencies...
if exist "%ROOT%\node_modules" (
    echo        node_modules ready.
    goto :STEP3
)
echo        Installing frontend packages via %RUNNER%...
if "%RUNNER%"=="pnpm" (
    call pnpm install
) else (
    call npm.cmd ci
)
if errorlevel 1 goto :ERR_FRONTEND

:STEP3
REM --- 3) Python venv and backend dependencies ---
echo [3/6] Checking Python virtual environment and backend packages...
set "VENV=%ROOT%\engine\.venv"
set "VENV_PY=%VENV%\Scripts\python.exe"

if exist "%VENV_PY%" goto :CHECK_PIP
echo        Creating Python virtual environment at engine\.venv...
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -m venv "%VENV%"
    goto :VENV_DONE
)
where python >nul 2>&1
if errorlevel 1 goto :ERR_PYTHON
python -m venv "%VENV%"

:VENV_DONE
if errorlevel 1 goto :ERR_VENV

:CHECK_PIP
"%VENV_PY%" -c "import fastapi,uvicorn,sherpa_onnx,faster_whisper,av,mss,rapidocr_onnxruntime,cv2,pyautogui,sounddevice,onnxruntime,httpx,psutil,pyperclip,pypdf,docx,openpyxl,pptx" >nul 2>&1
if not errorlevel 1 (
    echo        All offline backend Python packages already installed.
    goto :STEP4
)
echo        Installing or updating backend packages from engine\requirements.txt...
"%VENV_PY%" -m pip install -r "%ROOT%\engine\requirements.txt"
if not errorlevel 1 goto :STEP4
echo [WARN]  pip install failed - checking core offline packages...
"%VENV_PY%" -c "import fastapi,uvicorn,sherpa_onnx,rapidocr_onnxruntime,pyautogui" >nul 2>&1
if errorlevel 1 goto :ERR_PIP

:STEP4
REM --- 4) Ollama local LLM check and llama3.2 pull ---
echo [4/6] Checking Ollama ^(offline local LLM runtime^)...
set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if exist "%OLLAMA_EXE%" goto :OLLAMA_FOUND
set "OLLAMA_CMD="
for /f "delims=" %%O in ('where ollama 2^>nul') do if not defined OLLAMA_CMD set "OLLAMA_CMD=%%O"
if defined OLLAMA_CMD set "OLLAMA_EXE=%OLLAMA_CMD%"

:OLLAMA_FOUND
if exist "%OLLAMA_EXE%" goto :OLLAMA_RUN
echo        Ollama not found. Attempting official Windows installer...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "try { $s = Join-Path $env:TEMP 'ollama-install.ps1'; Invoke-WebRequest -UseBasicParsing -Uri 'https://ollama.com/install.ps1' -OutFile $s; & $s; Remove-Item -LiteralPath $s -Force -ErrorAction SilentlyContinue } catch { Write-Warning $_.Exception.Message }"
if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not exist "%OLLAMA_EXE%" (
    echo [WARN]  Ollama not installed. Deterministic offline intent rules remain available.
    goto :STEP5
)

:OLLAMA_RUN
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "try { $null = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2; exit 0 } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 goto :OLLAMA_MODEL
echo        Starting local Ollama service...
start "" /B /MIN "%OLLAMA_EXE%" serve >nul 2>&1
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "for($i=0;$i -lt 15;$i++){ try{ $null=Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2; exit 0 } catch { Start-Sleep -Seconds 1 } }; exit 1" >nul 2>&1

:OLLAMA_MODEL
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "try { $t=Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2; if(@($t.models | Where-Object { $_.name -like 'llama3.2*' }).Count -gt 0){ exit 0 } else { exit 2 } } catch { exit 1 }" >nul 2>&1
set "OCODE=%ERRORLEVEL%"
if "%OCODE%"=="0" (
    echo        Ollama and llama3.2 ready.
    goto :STEP5
)
if "%OCODE%"=="2" (
    echo        Pulling llama3.2 model ^(first online setup only^)...
    "%OLLAMA_EXE%" pull llama3.2
    if errorlevel 1 echo [WARN]  Could not pull llama3.2. Deterministic offline intent rules remain active.
    goto :STEP5
)
echo [WARN]  Ollama service did not respond; deterministic offline intent rules remain active.

:STEP5
if /i "%~1"=="--check" goto :CHECK_OK

REM --- 5) Start FastAPI P.E.K.K.A backend ---
echo [5/6] Starting P.E.K.K.A offline backend on http://127.0.0.1:8000...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\engine\restart_stale_backend.ps1" -Root "%ROOT%" -PythonExe "%VENV_PY%"
if errorlevel 1 goto :ERR_BACKEND_REFRESH
set "START_BACKEND=1"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "try { $h=Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2; if(-not ($h.model -like '*parakeet*' -or $h.model -like '*whisper*')){ exit 3 }; try { $vs=Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/voice/status' -TimeoutSec 2; if($vs.offline -eq $true){ exit 0 } else { exit 2 } } catch { exit 2 } } catch { exit 1 }"
set "HCODE=%ERRORLEVEL%"

if "%HCODE%"=="3" goto :ERR_PORT8000
if "%HCODE%"=="0" (
    echo        Up-to-date P.E.K.K.A offline backend already running.
    set "START_BACKEND=0"
    goto :WAIT_BACKEND
)
if "%HCODE%"=="2" (
    echo [ERROR] Existing speech backend did not pass its offline compatibility check.
    echo         Close that backend manually, then run this launcher again.
    goto :ERR_BACKEND_REFRESH
)

start "PEKKA-Backend" /MIN "%VENV_PY%" -m uvicorn --app-dir "%ROOT%" engine.main:app --host 127.0.0.1 --port 8000 --no-access-log

:WAIT_BACKEND
echo        Waiting for offline speech models ^(Parakeet / Whisper^) to be ready...
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "for($i=0;$i -lt 120;$i++){ try{ $h=Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health' -TimeoutSec 2; if($h.ready){ Write-Host ('       Backend ready (model=' + $h.model + ')'); exit 0 } } catch {}; Start-Sleep -Seconds 2 }; Write-Warning 'Backend readiness timed out; starting UI anyway.'; exit 0"

REM --- 6) Launch Tauri floating desktop UI ---
echo.
echo [6/6] Starting P.E.K.K.A desktop app...
taskkill /IM pekka.exe /F >nul 2>&1
taskkill /IM app.exe /F >nul 2>&1
for /f "tokens=5" %%P in ('netstat -ano 2^>nul ^| findstr ":3000.*LISTENING"') do taskkill /PID %%P /F >nul 2>&1
timeout /t 1 /nobreak >nul
if "%RUNNER%"=="pnpm" (
    call pnpm exec tauri dev
) else (
    call npm.cmd exec -- tauri dev
)
if errorlevel 1 (
    echo.
    echo P.E.K.K.A exited with an error. See output above.
    pause
)

if "%START_BACKEND%"=="1" (
    for /f "tokens=5" %%P in ('netstat -ano 2^>nul ^| findstr "127.0.0.1:8000.*LISTENING"') do taskkill /PID %%P /F >nul 2>&1
)
goto :EOF

:CHECK_OK
echo [CHECK] Setup verification passed.
goto :EOF

:ERR_NODE
echo [ERROR] Node.js not found. Install Node.js from https://nodejs.org and retry.
if "%CHECK_MODE%"=="0" pause
exit /b 1

:ERR_CARGO
echo [ERROR] Rust/Cargo not found. Install from https://rustup.rs and retry.
if "%CHECK_MODE%"=="0" pause
exit /b 1

:ERR_FRONTEND
echo [ERROR] Frontend dependency installation failed.
if "%CHECK_MODE%"=="0" pause
exit /b 1

:ERR_PYTHON
echo [ERROR] Python 3.11+ not found. Install Python and retry.
if "%CHECK_MODE%"=="0" pause
exit /b 1

:ERR_VENV
echo [ERROR] Could not create Python virtual environment.
if "%CHECK_MODE%"=="0" pause
exit /b 1

:ERR_PIP
echo [ERROR] Core backend packages are missing. Connect to the internet once to install requirements, then run offline.
if "%CHECK_MODE%"=="0" pause
exit /b 1

:ERR_PORT8000
echo [ERROR] Another non-P.E.K.K.A service is occupying port 8000. Close it and retry.
if "%CHECK_MODE%"=="0" pause
exit /b 1

:ERR_BACKEND_REFRESH
echo [ERROR] Could not safely refresh the existing P.E.K.K.A backend on port 8000.
if "%CHECK_MODE%"=="0" pause
exit /b 1

"""Jarvis-adapted fast desktop actions for P.E.K.K.A (apps, files, clipboard, media, system status)."""

from __future__ import annotations

import ctypes
import datetime as dt
import difflib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any

from engine.vision.docs import resolve_user_path

logger = logging.getLogger("pekka.actions")
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_USER_DIRS = ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")

_APPS_CACHE: tuple[float, list[dict[str, str]]] = (0.0, [])
_APP_ALIASES = {
    "chrome": "google chrome",
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "code": "visual studio code",
    "edge": "microsoft edge",
    "explorer": "file explorer",
    "files": "file explorer",
    "word": "word",
    "excel": "excel",
    "powerpoint": "powerpoint",
    "cmd": "command prompt",
    "terminal": "terminal",
    "spotify": "spotify",
    "calc": "calculator",
    "settings": "settings",
    "store": "microsoft store",
    "teams": "microsoft teams",
    "notepad": "notepad",
    "whatsapp": "whatsapp",
}
_APP_PROCESS = {
    "calculator": "calculatorapp",
    "calc": "calculatorapp",
    "settings": "systemsettings",
    "photos": "photos",
    "camera": "windowscamera",
    "snipping tool": "snippingtool",
    "paint": "mspaint",
    "word": "winword",
    "powerpoint": "powerpnt",
    "edge": "msedge",
    "vs code": "code",
    "vscode": "code",
}
_PROTECTED_PROCS = {
    "explorer", "winlogon", "csrss", "lsass", "services", "svchost", "system", "dwm",
    "python", "pythonw", "applicationframehost", "shellexperiencehost",
    "startmenuexperiencehost", "searchhost", "sihost", "runtimebroker",
    "textinputhost", "ctfmon", "fontdrvhost", "lockapp",
}


def _apps() -> list[dict[str, str]]:
    global _APPS_CACHE
    if time.time() - _APPS_CACHE[0] < 600 and _APPS_CACHE[1]:
        return _APPS_CACHE[1]
    if os.name != "nt":
        return []
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
        capture_output=True,
        text=True,
        timeout=25,
        creationflags=_CREATE_NO_WINDOW,
    )
    if proc.returncode != 0:
        return _APPS_CACHE[1]
    raw = (proc.stdout or "").strip()
    data = json.loads(raw or "[]")
    items = data if isinstance(data, list) else [data]
    apps = [{"name": a["Name"], "id": a["AppID"]} for a in items if isinstance(a, dict) and a.get("Name")]
    _APPS_CACHE = (time.time(), apps)
    return apps


def warm_app_index() -> None:
    """Pre-populate Windows Start Menu app list at backend startup."""
    try:
        _apps()
    except Exception:  # noqa: BLE001
        pass


def _match_apps(query: str) -> list[tuple[float, dict[str, str]]]:
    q = _APP_ALIASES.get(query.lower().strip(), query.lower().strip())
    scored: list[tuple[float, dict[str, str]]] = []
    for app in _apps():
        n = app["name"].lower()
        if n == q:
            score = 1.0
        elif n.startswith(q):
            score = 0.92
        elif re.search(rf"\b{re.escape(q)}\b", n):
            score = 0.85
        elif q in n:
            score = 0.75
        else:
            score = difflib.SequenceMatcher(None, q, n).ratio() * 0.8
        if re.search(r"uninstall|readme|help|documentation|release notes", n):
            score -= 0.3
        scored.append((score, app))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored


def find_apps(query: str) -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        return {"success": False, "message": "Missing app query."}
    return {"success": True, "matches": [{"name": a["name"], "score": round(s, 2)} for s, a in _match_apps(q)[:8] if s > 0.4]}


def open_app(name: str) -> dict[str, Any]:
    target = (name or "").strip()
    if not target:
        return {"success": False, "message": "open_app requires 'name'."}
    ranked = _match_apps(target)
    if ranked and ranked[0][0] >= 0.6:
        app = ranked[0][1]
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app['id']}"], creationflags=_CREATE_NO_WINDOW)
        return {
            "success": True,
            "opened": app["name"],
            "requested": target,
            "message": f"Opened {app['name']}.",
        }
    exe = shutil.which(target) or shutil.which(target + ".exe")
    if exe:
        subprocess.Popen([exe], creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        return {"success": True, "opened": exe, "requested": target, "message": f"Opened {target}."}
    close = [a["name"] for s, a in ranked[:5] if s > 0.35]
    hint = f" Closest: {', '.join(close)}." if close else ""
    return {"success": False, "message": f"No installed app matches '{target}'.{hint}"}


def close_app(name: str) -> dict[str, Any]:
    import psutil

    target = (name or "").strip().lower().removesuffix(".exe")
    target = _APP_PROCESS.get(target, target)
    if not target:
        return {"success": False, "message": "close_app requires 'name'."}
    if target in _PROTECTED_PROCS:
        return {"success": False, "message": f"Refusing to terminate protected Windows process '{target}'."}
    procs = [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower().removesuffix(".exe") == target]
    if not procs:
        return {"success": False, "message": f"No running process named '{target}'."}
    for p in procs:
        try:
            p.terminate()
        except psutil.Error:
            pass
    gone, alive = psutil.wait_procs(procs, timeout=4)
    return {
        "success": True,
        "closed_processes": len(gone),
        "still_running": len(alive),
        "name": target,
        "message": f"Closed {len(gone)} {target} process(es).",
    }


def open_url(url: str) -> dict[str, Any]:
    raw = (url or "").strip()
    if not raw:
        return {"success": False, "message": "open_url requires 'url'."}
    if not re.match(r"^https?://", raw, re.I):
        if re.match(r"^[\w-]+(\.[\w-]+)+(/.*)?$", raw):
            raw = "https://" + raw
        else:
            return {"success": False, "message": f"'{raw}' is not a valid web URL."}
    if os.name == "nt":
        os.startfile(raw)  # noqa: S606
    return {"success": True, "opened": raw, "message": f"Opened {raw}."}


def find_files(query: str, *, folder: str = "", extension: str = "", limit: int = 20) -> dict[str, Any]:
    q = (query or "").strip().lower()
    if not q and not extension:
        return {"success": False, "message": "find_files requires 'query' or 'extension'."}
    roots = [resolve_user_path(folder)] if folder.strip() else [Path.home() / d for d in _USER_DIRS]
    ext = (extension or "").strip().lower().lstrip(".")
    cap = max(1, min(int(limit), 50))
    deadline = time.time() + 6.0
    hits: list[dict[str, Any]] = []
    for root in roots:
        if not root.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in ("node_modules", "__pycache__", "AppData", ".venv")]
            for name in dirnames + filenames:
                low = name.lower()
                if q in low and (not ext or low.endswith("." + ext)):
                    full = Path(dirpath) / name
                    try:
                        st = full.stat()
                    except OSError:
                        continue
                    hits.append({
                        "path": str(full),
                        "name": name,
                        "folder": full.is_dir(),
                        "size_kb": round(st.st_size / 1024),
                        "modified": dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                    })
            if len(hits) >= cap or time.time() > deadline:
                break
        if len(hits) >= cap or time.time() > deadline:
            break
    hits.sort(key=lambda h: h["modified"], reverse=True)
    return {"success": True, "query": query, "results": hits[:cap], "count": len(hits[:cap])}


def list_folder(path: str) -> dict[str, Any]:
    p = resolve_user_path(path or "Desktop")
    if not p.is_dir():
        return {"success": False, "message": f"'{p}' is not a folder."}
    entries: list[dict[str, Any]] = []
    try:
        all_items = list(p.iterdir())
    except OSError as exc:
        return {"success": False, "message": f"Cannot list '{p}': {exc}"}
    for e in sorted(all_items, key=lambda x: (not x.is_dir(), x.name.lower()))[:150]:
        try:
            entries.append({"name": e.name, "path": str(e), "folder": e.is_dir(), "size_kb": None if e.is_dir() else round(e.stat().st_size / 1024)})
        except OSError:
            continue
    return {"success": True, "folder": str(p), "entries": entries, "total": len(all_items)}


def open_path(path: str) -> dict[str, Any]:
    p = resolve_user_path(path)
    if not p.exists():
        return {"success": False, "message": f"Path does not exist: {p}"}
    if os.name == "nt":
        os.startfile(str(p))  # noqa: S606
    return {"success": True, "opened": str(p), "kind": "folder" if p.is_dir() else "file", "message": f"Opened {p.name}."}


def recent_downloads(limit: int = 10) -> dict[str, Any]:
    dl = Path.home() / "Downloads"
    if not dl.is_dir():
        return {"success": True, "results": []}
    files = []
    try:
        items = list(dl.iterdir())
    except OSError as exc:
        return {"success": False, "results": [], "message": f"Cannot read Downloads: {exc}"}
    for item in items:
        if item.is_file() and not item.name.startswith("."):
            try:
                st = item.stat()
                files.append((st.st_mtime, {"name": item.name, "path": str(item), "size_kb": round(st.st_size / 1024), "modified": dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")}))
            except OSError:
                continue
    files.sort(key=lambda x: x[0], reverse=True)
    return {"success": True, "results": [f[1] for f in files[: max(1, min(limit, 30))]]}


def clipboard_get() -> dict[str, Any]:
    import pyperclip

    text = pyperclip.paste() or ""
    return {"success": True, "text": text[:4000], "length": len(text), "truncated": len(text) > 4000}


def clipboard_set(text: str) -> dict[str, Any]:
    import pyperclip

    pyperclip.copy(text)
    return {"success": True, "copied_characters": len(text), "message": f"Copied {len(text)} characters to clipboard."}


def paste_text(text: str) -> dict[str, Any]:
    """Jarvis-style instant Unicode typing via clipboard + Ctrl+V, restoring prior clipboard."""
    import pyautogui
    import pyperclip

    if not text:
        return {"success": False, "message": "Missing text to type."}
    saved = ""
    try:
        saved = pyperclip.paste() or ""
    except Exception:  # noqa: BLE001
        pass
    pyperclip.copy(text)
    time.sleep(0.04)
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.12)
    try:
        pyperclip.copy(saved)
    except Exception:  # noqa: BLE001
        pass
    return {"success": True, "typed_characters": len(text), "message": f"Typed {len(text)} characters."}


def _tap_vk(vk: int) -> None:
    if os.name != "nt":
        return
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)


def media_control(command: str) -> dict[str, Any]:
    cmd = (command or "").strip().lower()
    vks = {
        "play_pause": 0xB3,
        "play": 0xB3,
        "pause": 0xB3,
        "next": 0xB0,
        "previous": 0xB1,
        "prev": 0xB1,
        "stop": 0xB2,
        "mute": 0xAD,
        "volume_up": 0xAF,
        "volume_down": 0xAE,
    }
    vk = vks.get(cmd)
    if vk is None:
        return {"success": False, "message": f"Unknown media command '{command}'."}
    _tap_vk(vk)
    return {"success": True, "command": cmd, "message": f"Media command '{cmd}' executed."}


def system_status() -> dict[str, Any]:
    import psutil

    vm = psutil.virtual_memory()
    cpu = psutil.cpu_percent(interval=0.2)
    bat = psutil.sensors_battery()
    disks = []
    for part in psutil.disk_partitions(all=False):
        if "fixed" not in part.opts and not part.fstype:
            continue
        try:
            u = psutil.disk_usage(part.mountpoint)
            disks.append({"drive": part.mountpoint, "used_percent": u.percent, "free_gb": round(u.free / 1024**3, 1)})
        except OSError:
            continue
    return {
        "success": True,
        "cpu_percent": round(cpu, 1),
        "memory_percent": round(vm.percent, 1),
        "memory_used_gb": round(vm.used / 1024**3, 1),
        "memory_total_gb": round(vm.total / 1024**3, 1),
        "disks": disks,
        "battery": None if bat is None else {"percent": round(bat.percent), "charging": bat.power_plugged},
    }

"""Tool specs & execution for P.E.K.K.A (Jarvis-aligned native tool schemas + execution)."""

from __future__ import annotations

import asyncio
from typing import Any

from engine.vision.service import capture_screen_array, execute_action, run_ocr, screenshot_base64
from .intent import Intent


class ToolExecutionError(RuntimeError):
    """Raised when a tool execution fails."""


def _obj(props: dict[str, Any] | None = None, required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": props or {}, "required": required or []}


_S = {"type": "string"}
_I = {"type": "integer"}
_B = {"type": "boolean"}
_ARR_S = {"type": "array", "items": {"type": "string"}}

# Native function declarations for Gemini / structured tool-calling LLMs.
# Each maps directly either to an engine.vision.service action or pekka_ocr / pekka_screen.
JARVIS_TOOLS: list[dict[str, Any]] = [
    {"name": "open_app", "description": "Open an installed Windows app by name (e.g. 'chrome', 'spotify', 'notepad', 'whatsapp', 'vs code').", "parameters": _obj({"name": _S}, ["name"])},
    {"name": "find_apps", "description": "Search installed Windows apps matching a query.", "parameters": _obj({"query": _S}, ["query"])},
    {"name": "close_app", "description": "Close a running application by name.", "parameters": _obj({"name": _S}, ["name"])},
    {"name": "open_url", "description": "Open a URL in the default browser.", "parameters": _obj({"url": _S}, ["url"])},
    {"name": "open_folder", "description": "Open a named folder (e.g. 'Physics', 'Downloads') or path in File Explorer.", "parameters": _obj({"name": _S, "path": _S})},
    {"name": "find_files", "description": "Search Desktop, Documents, Downloads, Pictures, Music, Videos for matching files/folders, newest first.", "parameters": _obj({"query": _S, "folder": _S, "extension": _S, "limit": _I})},
    {"name": "list_folder", "description": "List files and subfolders in a folder.", "parameters": _obj({"path": _S}, ["path"])},
    {"name": "open_path", "description": "Open a file or folder with its Windows default app.", "parameters": _obj({"path": _S}, ["path"])},
    {"name": "select_files", "description": "Find files in a folder and highlight/select them in Explorer.", "parameters": _obj({"folder": _S, "name_contains": _S, "extension": _S}, ["folder"])},
    {"name": "recent_downloads", "description": "List the newest files in Downloads.", "parameters": _obj({"limit": _I})},
    {"name": "read_document", "description": "Read text/tables from a PDF, Word (.docx), Excel (.xlsx), PowerPoint (.pptx), text file, or image.", "parameters": _obj({"path": _S, "query": _S, "limit": _I}, ["path"])},
    {"name": "clipboard_get", "description": "Read current text from the Windows clipboard.", "parameters": _obj()},
    {"name": "clipboard_set", "description": "Copy text to the Windows clipboard.", "parameters": _obj({"text": _S}, ["text"])},
    {"name": "read_screen", "description": "Run local OCR on the screen and return all visible text in reading order.", "parameters": _obj()},
    {"name": "read_window", "description": "Read visible text inside a specific window using OCR.", "parameters": _obj({"window": _S})},
    {"name": "list_windows", "description": "List open visible windows with hwnd, title, and app name.", "parameters": _obj()},
    {"name": "window_control", "description": "Focus, minimize, maximize, restore, or close a window.", "parameters": _obj({"window": _S, "window_action": _S}, ["window", "window_action"])},
    {"name": "wait_for_window", "description": "Wait briefly for a window matching title/app to appear.", "parameters": _obj({"title": _S, "seconds": {"type": "number"}}, ["title"])},
    {"name": "find_controls", "description": "List interactive Windows UI Automation controls in a window.", "parameters": _obj({"window": _S, "text": _S, "limit": _I})},
    {"name": "click_text", "description": "Click a visible button, link, tab, or menu item by its label text (UIA first, OCR fallback).", "parameters": _obj({"text": _S, "window": _S, "double": _B, "button": _S}, ["text"])},
    {"name": "type_into", "description": "Type text into a UI field identified by its label.", "parameters": _obj({"label": _S, "text": _S, "window": _S, "submit": _B}, ["label", "text"])},
    {"name": "type", "description": "Type text into the currently focused window.", "parameters": _obj({"text": _S}, ["text"])},
    {"name": "hotkey", "description": "Press a keyboard shortcut such as ['ctrl','c'], ['ctrl','v'], ['alt','tab'], ['enter'].", "parameters": _obj({"keys": _ARR_S}, ["keys"])},
    {"name": "scroll", "description": "Scroll vertically (positive up, negative down).", "parameters": _obj({"amount": _I}, ["amount"])},
    {"name": "media", "description": "Control media playback/volume: play_pause, next, previous, stop, mute, volume_up, volume_down.", "parameters": _obj({"command": _S}, ["command"])},
    {"name": "system_status", "description": "Get current CPU %, RAM %, disk space, and battery status.", "parameters": _obj()},
    {"name": "screenshot", "description": "Capture a screenshot of the primary monitor.", "parameters": _obj()},
]

DIRECT_ACTIONS = {t["name"] for t in JARVIS_TOOLS} - {"read_screen", "screenshot"}


def direct_call_to_intent(name: str, args: dict[str, Any], *, response_text: str = "", done: bool = False) -> Intent:
    """Convert a native tool call (e.g. from Gemini) into an Intent checked by PermissionLayer."""
    clean_args = dict(args or {})
    action = str(clean_args.get("action") or "").lower()
    if name in {"read_screen", "screen_text", "ocr_screen"} or (
        name == "pekka_act" and action in {"screen_text", "read_screen", "ocr_screen"}
    ):
        return Intent(intent="tool", tool={"name": "pekka_ocr", "args": {}}, response_text=response_text, raw={"done": done, "direct": name})
    if name == "screenshot":
        return Intent(intent="tool", tool={"name": "pekka_screen", "args": {}}, response_text=response_text, raw={"done": done, "direct": name})
    if name in DIRECT_ACTIONS:
        return Intent(
            intent="tool",
            tool={"name": "pekka_act", "args": {"action": name, **clean_args}},
            response_text=response_text,
            raw={"done": done, "direct": name},
        )
    if name in {"pekka_act", "pekka_ocr", "pekka_screen", "pekka_run_task"}:
        return Intent(intent="tool", tool={"name": name, "args": clean_args}, response_text=response_text, raw={"done": done})
    return Intent(intent="noop", tool=None, response_text=response_text or f"Unknown tool {name}", raw={"done": True})


class ToolExecutor:
    async def execute(self, intent: Intent) -> dict[str, Any]:
        name = intent.tool_name
        args = intent.tool_args
        try:
            if name == "pekka_act":
                result = await asyncio.to_thread(execute_action, args)
                return {"ok": bool(result.get("success", True)), "result": result}
            if name == "pekka_ocr":
                image, width, height = await asyncio.to_thread(capture_screen_array)
                items = await asyncio.to_thread(run_ocr, image)
                return {"ok": True, "result": {"items": items, "count": len(items), "width": width, "height": height}}
            if name == "pekka_screen":
                image_b64, width, height = await asyncio.to_thread(screenshot_base64)
                return {"ok": True, "result": {"image": image_b64, "width": width, "height": height}}
            if name == "pekka_run_task":
                return await self._run_task(args)
            return {"ok": False, "error": f"unknown tool {name}"}
        except Exception as exc:  # noqa: BLE001
            raise ToolExecutionError(str(exc)) from exc

    async def _run_task(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            from engine.agent.runner import run_task  # type: ignore
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"task runner unavailable: {exc}"}
        task = str(args.get("task") or "")
        params = args.get("params") if isinstance(args.get("params"), dict) else {}
        result = await asyncio.to_thread(run_task, task, params)
        return {"ok": bool(result.get("success", True)), "result": result}

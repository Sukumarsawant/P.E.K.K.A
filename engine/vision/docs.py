"""Local document reader for P.E.K.K.A (PDF, Word, Excel, PowerPoint, text, and images via RapidOCR)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

TEXT_EXTS = {".txt", ".md", ".csv", ".json", ".log", ".py", ".js", ".ts", ".html", ".xml", ".yaml", ".yml", ".ini", ".cfg"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp"}
READABLE_EXTS = TEXT_EXTS | IMAGE_EXTS | {".pdf", ".docx", ".xlsx", ".pptx"}
PASSAGE_CHARS = 900
_USER_DIRS = ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")


def resolve_user_path(raw_path: str) -> Path:
    """Resolve explicit paths or relative Desktop/Documents/Downloads/home paths safely."""
    cleaned = (raw_path or "").strip().strip('"').strip("'")
    p = Path(os.path.expandvars(os.path.expanduser(cleaned)))
    if not p.is_absolute():
        first = p.parts[0].lower() if p.parts else ""
        named = next((d for d in _USER_DIRS if d.lower() == first), None)
        p = (Path.home() / named / Path(*p.parts[1:])) if named else (Path.home() / p)
    return p.resolve()


def _extract_pages(p: Path) -> list[tuple[str, str]]:
    ext = p.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(p))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError(f"{p.name} is password-protected.") from exc
        return [(f"p. {i}", (page.extract_text() or "").strip()) for i, page in enumerate(reader.pages, 1)]

    if ext == ".docx":
        import docx

        doc = docx.Document(str(p))
        parts: list[tuple[str, str]] = []
        chunk: list[str] = []
        sec = 1
        for para in doc.paragraphs:
            txt = para.text.strip()
            if txt:
                chunk.append(txt)
            if sum(len(c) for c in chunk) > 2500:
                parts.append((f"section {sec}", "\n".join(chunk)))
                chunk, sec = [], sec + 1
        for idx, table in enumerate(doc.tables, 1):
            rows = [" | ".join(cell.text.strip() for cell in row.cells) for row in table.rows]
            chunk.append(f"[table {idx}]\n" + "\n".join(rows))
        if chunk:
            parts.append((f"section {sec}", "\n".join(chunk)))
        return parts

    if ext == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(str(p), read_only=True, data_only=True)
        out: list[tuple[str, str]] = []
        try:
            for ws in wb.worksheets:
                rows: list[str] = []
                for row in ws.iter_rows(values_only=True):
                    if any(v is not None for v in row):
                        rows.append(" | ".join("" if v is None else str(v) for v in row))
                    if len(rows) >= 2000:
                        rows.append("...(more rows)")
                        break
                out.append((f"sheet {ws.title}", "\n".join(rows)))
        finally:
            wb.close()
        return out

    if ext == ".pptx":
        from pptx import Presentation

        out = []
        for idx, slide in enumerate(Presentation(str(p)).slides, 1):
            texts = [
                sh.text_frame.text.strip()
                for sh in slide.shapes
                if getattr(sh, "has_text_frame", False) and sh.text_frame.text.strip()
            ]
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
                texts.append("[notes] " + slide.notes_slide.notes_text_frame.text.strip())
            out.append((f"slide {idx}", "\n".join(texts)))
        return out

    if ext in IMAGE_EXTS:
        import cv2
        from engine.vision.service import run_ocr

        bgr = cv2.imread(str(p))
        if bgr is None:
            raise RuntimeError(f"Could not decode image '{p.name}'.")
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        items = run_ocr(rgb)
        return [("image", "\n".join(it["text"] for it in items if it.get("text")))]

    if ext in TEXT_EXTS:
        text = p.read_text(encoding="utf-8", errors="replace")
        return [(f"part {i // 6000 + 1}", text[i : i + 6000]) for i in range(0, max(1, len(text)), 6000)]

    raise RuntimeError(f"Unsupported file type '{ext}'. Supported: PDF, DOCX, XLSX, PPTX, images, and text.")


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def _select_passages(parts: list[tuple[str, str]], query: str, limit: int = 6) -> list[dict[str, str]]:
    want = _words(query)
    chunks: list[tuple[str, str]] = []
    for where, text in parts:
        paras = [x.strip() for x in re.split(r"\n\s*\n|(?<=[.!?])\s{2,}", text) if x.strip()] or [text]
        buf = ""
        for para in paras:
            if len(buf) + len(para) > PASSAGE_CHARS and buf:
                chunks.append((where, buf))
                buf = ""
            buf = (buf + "\n" + para).strip()
        if buf:
            chunks.append((where, buf))
    scored = sorted(((len(want & _words(t)), i, where, t) for i, (where, t) in enumerate(chunks)), key=lambda x: (-x[0], x[1]))
    best = [x for x in scored if x[0] > 0][:limit] or scored[:limit]
    return [{"where": where, "text": t} for _s, _i, where, t in sorted(best, key=lambda x: x[1])]


def read_document(path: str, *, query: str = "", limit: int = 6) -> dict[str, Any]:
    """Read a document (or its matching passages if query is supplied) locally."""
    p = resolve_user_path(path)
    if not p.is_file():
        return {"success": False, "message": f"File not found: {p}"}
    parts = _extract_pages(p)
    if query.strip():
        passages = _select_passages(parts, query, limit=max(1, min(limit, 12)))
        return {
            "success": True,
            "path": str(p),
            "name": p.name,
            "query": query,
            "parts_total": len(parts),
            "passages": passages,
        }
    preview = [{"where": w, "text": t[:2000]} for w, t in parts[: max(1, min(limit, 8))]]
    return {
        "success": True,
        "path": str(p),
        "name": p.name,
        "parts_total": len(parts),
        "passages": preview,
    }

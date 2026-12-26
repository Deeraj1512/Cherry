"""
Cherry - tools/ocr_tools.py

Section 6: CPU-only OCR for the pixels that pywinauto's UIA tree cannot see
(canvas content, download bubbles, video overlays, Electron panes).

- Primary engine: Windows.Media.Ocr via winsdk (0 install size on Win11,
  50-150 ms per frame, DPI-aware). Used only when the optional winsdk
  package is installed - Cherry never requires it.
- Fallback: rapidocr-onnxruntime when Windows OCR returns nothing (dark
  themes / low contrast).
- Zero VRAM: OCR runs on CPU only, beside Whisper - never beside Ollama.

Integration: capture the ACTIVE WINDOW (not the whole screen), upscale 2x
when its height is below 1080p, return text boxes in SCREEN coordinates so
click_element can click them by number from the merged snapshot.
"""

import asyncio
import logging
import os
import tempfile

import numpy as np
import pyautogui
import pygetwindow as gw

import safety

log = logging.getLogger("cherry.ocr")

_ENGINES = {"checked": False, "winsdk": False, "rapid": False}


def _probe_engines() -> None:
    """Detect optional OCR engines once; both are strictly optional."""
    if _ENGINES["checked"]:
        return
    _ENGINES["checked"] = True
    try:
        import winsdk  # noqa: F401

        _ENGINES["winsdk"] = True
    except Exception:
        _ENGINES["winsdk"] = False
    try:
        import rapidocr_onnxruntime  # noqa: F401

        _ENGINES["rapid"] = True
    except Exception:
        _ENGINES["rapid"] = False
    if not _ENGINES["winsdk"] and not _ENGINES["rapid"]:
        log.info("[OCR] No OCR engine installed (winsdk / rapidocr) - OCR disabled.")


def _active_window_region():
    """Screen-space region of the active window, clamped to the desktop."""
    win = None
    try:
        win = gw.getActiveWindow()
    except Exception:
        pass
    try:
        screen_w, screen_h = pyautogui.size()
    except Exception:
        screen_w, screen_h = 1920, 1080
    if win is None:
        return (0, 0, screen_w, screen_h)
    try:
        left = max(0, int(win.left))
        top = max(0, int(win.top))
        width = min(int(win.width), screen_w - left)
        height = min(int(win.height), screen_h - top)
        if width <= 10 or height <= 10:
            return (0, 0, screen_w, screen_h)
        return (left, top, width, height)
    except Exception:
        return (0, 0, screen_w, screen_h)


def _capture_window_image():
    """PIL screenshot of the active window, 2x upscaled when small.
    Returns (image, screen_region, scale_factor)."""
    from PIL import Image  # noqa: F401 - verifies Pillow is importable

    region = _active_window_region()
    img = pyautogui.screenshot(region=region)
    scale = 1.0
    try:
        if img.height < 1080:  # Section 6: upscale 2x for small fonts
            img = img.resize((img.width * 2, img.height * 2))
            scale = 2.0
    except Exception:
        pass
    return img, region, scale


# ---------------------------------------------------------------------------
# Engine adapters
# ---------------------------------------------------------------------------
def _ocr_with_winsdk(png_path: str, region, scale: float) -> list:
    from winsdk.windows.globalization import Language
    from winsdk.windows.graphics.imaging import BitmapDecoder
    from winsdk.windows.media.ocr import OcrEngine
    from winsdk.windows.storage import FileAccessMode, StorageFile

    async def _run():
        engine = None
        try:
            engine = OcrEngine.try_create_from_language(Language("en-US"))
        except Exception:
            pass
        if engine is None:
            engine = OcrEngine.try_create_from_user_profile_language()
        if engine is None:
            return []
        file = await StorageFile.get_file_from_path_async(png_path)
        stream = await file.open_async(FileAccessMode.READ)
        try:
            decoder = await BitmapDecoder.create_async(stream)
            bitmap = await decoder.get_software_bitmap_async()
            result = await engine.recognize_async(bitmap)
        finally:
            try:
                stream.dispose()
            except Exception:
                pass
        lines = []
        for line in result.lines or []:
            lines.append([(w.text, w.bounding_rect) for w in (line.words or [])])
        return lines

    lines = asyncio.run(_run())
    left, top = region[0], region[1]
    entries = []
    for words in lines:
        if not words:
            continue
        text = " ".join(w[0] for w in words).strip()
        try:
            x0 = min(int(w[1].x) for w in words)
            y0 = min(int(w[1].y) for w in words)
            x1 = max(int(w[1].x + w[1].width) for w in words)
            y1 = max(int(w[1].y + w[1].height) for w in words)
        except Exception:
            continue
        entries.append({
            "label": text,
            "x": left + int(x0 / scale),
            "y": top + int(y0 / scale),
            "w": max(1, int((x1 - x0) / scale)),
            "h": max(1, int((y1 - y0) / scale)),
        })
    return entries


def _ocr_with_rapid(img, region, scale: float) -> list:
    from rapidocr_onnxruntime import RapidOCR

    engine = _ENGINES.get("rapid_engine")
    if engine is None:
        engine = RapidOCR()
        _ENGINES["rapid_engine"] = engine

    arr = np.array(img.convert("RGB"))
    raw, _elapsed = engine(arr)
    left, top = region[0], region[1]
    entries = []
    for item in raw or []:
        try:
            box, text, score = item[0], item[1], float(item[2])
        except Exception:
            continue
        text = str(text).strip()
        if score < 0.45 or not text:
            continue
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        entries.append({
            "label": text,
            "x": left + int(min(xs) / scale),
            "y": top + int(min(ys) / scale),
            "w": max(1, int((max(xs) - min(xs)) / scale)),
            "h": max(1, int((max(ys) - min(ys)) / scale)),
        })
    return entries


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def ocr_entries(max_entries: int = 20) -> list:
    """OCR text boxes for the active window in screen coordinates.
    Returns [] when no engine is installed or anything fails - never raises."""
    _probe_engines()
    if not (_ENGINES["winsdk"] or _ENGINES["rapid"]):
        return []
    if safety.STOP_EVENT.is_set():
        return []
    try:
        img, region, scale = _capture_window_image()
        entries = []
        if _ENGINES["winsdk"]:
            fd, png_path = tempfile.mkstemp(suffix=".png")
            os.close(fd)
            try:
                img.save(png_path)
                entries = _ocr_with_winsdk(png_path, region, scale)
            except Exception as exc:
                log.debug("winsdk OCR failed: %s", exc)
            finally:
                try:
                    os.remove(png_path)
                except Exception:
                    pass
        if not entries and _ENGINES["rapid"]:
            try:
                entries = _ocr_with_rapid(img, region, scale)
            except Exception as exc:
                log.debug("rapidocr failed: %s", exc)
        return entries[:max(1, int(max_entries))]
    except Exception as exc:
        log.debug("OCR skipped: %s", exc)
        return []


def screenshot_ocr() -> str:
    """Observation tool (read-only): force an OCR pass and return the merged
    numbered snapshot (UIA + OCR) so pixel text becomes clickable by number."""
    from . import app_tools

    if safety.active_window_is_agent_terminal():
        return "(no OCR: Cherry's own terminal is focused)"
    if not (_ENGINES["winsdk"] or _ENGINES["rapid"]):
        _probe_engines()
        if not (_ENGINES["winsdk"] or _ENGINES["rapid"]):
            return ("(OCR unavailable: install 'winsdk' or 'rapidocr-onnxruntime' "
                    "to read pixel text; UIA snapshot below)\n"
                    + app_tools.get_screen_elements())
    return app_tools.get_screen_elements()

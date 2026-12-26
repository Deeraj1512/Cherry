# Cherry - safety.py
# Guard-rails for Cherry. Audit patches implemented here.

import ctypes
import json
import logging
import os
import re
import threading

import keyboard
import numpy as np
import pygetwindow as gw
import sounddevice as sd

import config
import overlay_ui
import voice

log = logging.getLogger("cherry.safety")

# P-08 / B-4: the mid-task stop flag.
STOP_EVENT = threading.Event()

AFFIRMATIVE_WORDS = (
    "yes", "yeah", "yep", "yup", "ok", "okay", "haan", "haa", "karo",
    "confirm", "send", "submit", "go ahead", "sure", "ok done", "proceed",
)
NEGATIVE_WORDS = (
    "no", "nope", "not", "cancel", "stop", "abort", "dont", "don't", "wait",
    "nahi", "nahin",
)

_OWN_CONSOLE_HWND = 0
_OWN_CONSOLE_PID = 0
_OWN_CONSOLE_TITLE = ""

def _record_own_console() -> None:
    global _OWN_CONSOLE_HWND, _OWN_CONSOLE_PID, _OWN_CONSOLE_TITLE
    if os.name != "nt":
        return
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = kernel32.GetConsoleWindow()
        if not hwnd:
            return
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        buf = ctypes.create_unicode_buffer(512)
        kernel32.GetConsoleTitleW(buf, 512)
        _OWN_CONSOLE_HWND = int(hwnd)
        _OWN_CONSOLE_PID = int(pid.value)
        _OWN_CONSOLE_TITLE = (buf.value or "").strip().lower()
    except Exception:
        pass

_record_own_console()

def _window_pid(hwnd) -> int:
    if not hwnd:
        return 0
    try:
        pid = ctypes.c_ulong(0)
        ctypes.windll.user32.GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid))
        return int(pid.value)
    except Exception:
        return 0

def is_agent_terminal(window_title: str) -> bool:
    low = (window_title or "").strip().lower()
    if not low or not _OWN_CONSOLE_TITLE:
        return False
    return low == _OWN_CONSOLE_TITLE

def active_window_is_agent_terminal() -> bool:
    try:
        win = gw.getActiveWindow()
    except Exception:
        win = None
    if win is None:
        return False
    try:
        hwnd = getattr(win, "_hWnd", 0)
        if _OWN_CONSOLE_HWND and int(hwnd or 0) == _OWN_CONSOLE_HWND:
            return True
        if _OWN_CONSOLE_PID and _window_pid(hwnd) == _OWN_CONSOLE_PID:
            return True
    except Exception:
        pass
    return is_agent_terminal(getattr(win, "title", ""))

# ---------------------------------------------------------------------------
# Keyword classification (P-05) - Uses whole-word regex matching
# ---------------------------------------------------------------------------
def classify_risk(command_text: str, tool_args: dict) -> str:
    """Classify a request as 'financial' | 'credential' | 'destructive' |
    'system' | ''. Financial and credential requests are hard blocks;
    destructive requests are allowed but the tool layer asks first."""
    haystacks = [(command_text or "").lower()]
    try:
        haystacks.append(json.dumps(tool_args or {}, ensure_ascii=False).lower())
    except (TypeError, ValueError):
        haystacks.append(str(tool_args).lower())

    try:
        active = gw.getActiveWindow()
        title = ((active.title if active is not None else "") or "").strip().lower()
        if title and title != _OWN_CONSOLE_TITLE:
            haystacks.append(title)
    except Exception:
        pass

    joined = " || ".join(haystacks)
    
    # Use whole-word regex matching to prevent false positives 
    # (e.g., "play" matching "pay", or "party" matching "pay")
    for pattern in config.FINANCIAL_KEYWORDS:
        if re.search(pattern, joined, re.IGNORECASE):
            return "financial"
    for pattern in config.CREDENTIAL_KEYWORDS:
        if re.search(pattern, joined, re.IGNORECASE):
            return "credential"
    for pattern in config.SYSTEM_TOOL_KEYWORDS:
        if re.search(pattern, joined, re.IGNORECASE):
            return "system"
    for pattern in config.DESTRUCTIVE_FILE_KEYWORDS:
        if re.search(pattern, joined, re.IGNORECASE):
            return "destructive"
    return ""

def is_safe_to_execute(command_text: str, tool_args: dict) -> bool:
    risk = classify_risk(command_text, tool_args)
    if risk in ("financial", "credential", "system"):
        log.warning("[SAFETY] Blocked %s request: %r / %r",
                    risk, (command_text or "")[:60], str(tool_args)[:80])
        return False
    return True

# ---------------------------------------------------------------------------
# Voice confirmation gate (S-2 / C-3) + bottom-right toast
# ---------------------------------------------------------------------------
def _toast_action_text(action_description: str) -> str:
    text = (action_description or "").strip()
    if not text:
        text = "proceed with this action"
    return "Confirm: " + text[0].upper() + text[1:] + "?"

def _close_toast(toast) -> None:
    if toast is None:
        return
    try:
        toast.close()
    except Exception:
        pass

def request_voice_confirmation(action_description: str, whisper_model) -> bool:
    winsound_beep = True
    try:
        import winsound
        if winsound_beep:
            winsound.Beep(1100, 120)
    except Exception:
        pass

    log.info("[CONFIRM] Asking: %s", action_description)

    toast = None
    try:
        toast = overlay_ui.show_confirmation_toast(
            _toast_action_text(action_description),
            float(config.CONFIRM_TIMEOUT_SECONDS),
        )
    except Exception:
        toast = None

    voice.speak("Should I proceed? Say yes or press Enter.")
    overlay_ui.set_status("recording", "Waiting for your confirmation...")

    enter_pressed = False
    clicked = None
    stop_seen = False
    frames_needed = int(config.SAMPLE_RATE * config.CONFIRM_TIMEOUT_SECONDS)
    chunk_size = 1024
    chunks = []
    collected = 0
    try:
        with sd.InputStream(
            samplerate=config.SAMPLE_RATE, channels=1, dtype="float32"
        ) as stream:
            while collected < frames_needed:
                if keyboard.is_pressed("enter"):
                    enter_pressed = True
                    break
                if toast is not None and toast.decided.is_set() \
                        and toast.result in ("yes", "no"):
                    clicked = toast.result
                    break
                if STOP_EVENT.is_set():
                    stop_seen = True
                    break
                try:
                    data, _overflow = stream.read(chunk_size)
                except OverflowError:
                    continue
                chunks.append(data.copy())
                collected += data.shape[0]
    except Exception as exc:
        log.error("[CONFIRM] Listening failed: %s", exc)
        _close_toast(toast)
        return False
    finally:
        _close_toast(toast)

    if stop_seen:
        log.info("[CONFIRM] Stop requested - cancelled.")
        return False
    if enter_pressed:
        log.info("[CONFIRM] Enter pressed - confirmed.")
        return True
    if clicked:
        log.info("[CONFIRM] Toast button clicked: %s", clicked)
        return clicked == "yes"

    if not chunks:
        return False
    audio = np.concatenate(chunks, axis=0)[:, 0].astype(np.float32)
    heard = voice.transcribe(audio, whisper_model).lower().strip()
    log.info("[CONFIRM] Heard: '%s'", heard or "(nothing)")
    if not heard:
        return False
    words = [w.strip(".,!?;:'\"") for w in heard.split()]
    if any(w in NEGATIVE_WORDS for w in words):
        return False
    return any(w in AFFIRMATIVE_WORDS for w in words)

"""
Cherry - safety.py

Guard-rails for Cherry. Audit patches implemented here:

- P-05 (C-1/C-2/S-1): the old single RESTRICTED_KEYWORDS list is replaced by
  three keyword classes - FINANCIAL / CREDENTIAL (hard blocks) and
  DESTRUCTIVE (requires tool-layer confirmation). Folders, apps and media
  extensions are LEGAL again (Rule 1).
- S-3: Cherry's own console is identified by its recorded PID / window
  handle (not fuzzy token matching), so VS Code terminals and unrelated
  PowerShell windows are never falsely blocked.
- S-2 (C-3): confirmations beep first, speak the exact owner-approved phrase
  "Should I proceed? Say yes or press Enter." and listen for 7 seconds,
  default-deny, negatives beat affirmatives.
- P-08: STOP_EVENT lives here (imported by brain.py and the tools) so every
  long operation can check for a mid-task stop without circular imports.
- Overlay: every confirmation now ALSO shows the bottom-right toast with
  clickable [Yes / Proceed] and [No / Cancel] buttons, synced with the
  7-second voice 'Yes' / Enter listener (mouse, keyboard or voice).
"""

import ctypes
import json
import logging
import os
import threading

import keyboard
import numpy as np
import pygetwindow as gw
import sounddevice as sd

import config
import overlay_ui
import voice

log = logging.getLogger("cherry.safety")

# P-08 / B-4: the mid-task stop flag. brain.py re-exports this as STOP_EVENT;
# main.py / tray set it; every long tool and every agent step checks it.
STOP_EVENT = threading.Event()

# Words that count as a clear affirmative / negative.
AFFIRMATIVE_WORDS = (
    "yes", "yeah", "yep", "yup", "ok", "okay", "haan", "haa", "karo",
    "confirm", "send", "submit", "go ahead", "sure", "ok done", "proceed",
)
NEGATIVE_WORDS = (
    "no", "nope", "not", "cancel", "stop", "abort", "dont", "don't", "wait",
    "nahi", "nahin",
)

# ---------------------------------------------------------------------------
# Own-console identity (S-3): recorded once at import time.
# Under pythonw.exe there is no console at all, so nothing is recorded and
# only windows matching the recorded handle/PID are ever treated as ours.
# ---------------------------------------------------------------------------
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
    """True only for the exact console window Cherry was launched from."""
    low = (window_title or "").strip().lower()
    if not low or not _OWN_CONSOLE_TITLE:
        return False
    return low == _OWN_CONSOLE_TITLE


def active_window_is_agent_terminal() -> bool:
    """PID/handle-based check (S-3): is the FOREGROUND window Cherry's own
    console? Falls back to the exact-title match."""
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
# Keyword classification (P-05)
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

    # Active window title counts too - but never Cherry's own console title.
    try:
        active = gw.getActiveWindow()
        title = ((active.title if active is not None else "") or "").strip().lower()
        if title and title != _OWN_CONSOLE_TITLE:
            haystacks.append(title)
    except Exception:
        pass

    joined = " || ".join(haystacks)
    for keyword in config.FINANCIAL_KEYWORDS:
        if keyword.lower() in joined:
            return "financial"
    for keyword in config.CREDENTIAL_KEYWORDS:
        if keyword.lower() in joined:
            return "credential"
    for keyword in config.SYSTEM_TOOL_KEYWORDS:
        if keyword.lower() in joined:
            return "system"
    for keyword in config.DESTRUCTIVE_FILE_KEYWORDS:
        if keyword.lower() in joined:
            return "destructive"
    return ""


def is_safe_to_execute(command_text: str, tool_args: dict) -> bool:
    """Deterministic gate run before EVERY tool call. Financial, credential
    and system-utility surfaces are hard-blocked; destructive surfaces pass
    here and get a voice confirmation inside the tool itself."""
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
    """'click Send' -> 'Confirm: Click Send?' for the bottom-right toast."""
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
    """Beep, show the bottom-right toast ([Yes / Proceed] / [No / Cancel]),
    speak the exact owner-approved phrase "Should I proceed? Say yes or press
    Enter." and listen for CONFIRM_TIMEOUT_SECONDS. The user can confirm by
    VOICE ('yes'), KEYBOARD (Enter) or MOUSE (toast button); the top-bar Stop
    button cancels. Default-deny; negatives beat affirmatives."""
    winsound_beep = True
    try:
        import winsound
        if winsound_beep:
            winsound.Beep(1100, 120)
    except Exception:
        pass

    log.info("[CONFIRM] Asking: %s", action_description)

    # Bottom-right confirmation toast (None when the overlay is not running -
    # voice / Enter / Stop still work without it).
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
                if STOP_EVENT.is_set():          # top-bar Stop cancels too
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

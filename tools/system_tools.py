"""
Cherry - tools/system_tools.py

System-level controls: media playback, exact 0-100% volume (SY-1: keep the
key-spam approach - it is correct on stock Windows), plus the Section-4
universal keys: scroll, press_key, hotkey and stop_task (P-08/B-4).
"""

import logging
import time

import pyautogui

import safety

log = logging.getLogger("cherry.system")

MEDIA_KEYS = {
    "playpause": "playpause",
    "nexttrack": "nexttrack",
    "prevtrack": "prevtrack",
    "volumeup": "volumeup",
    "volumedown": "volumedown",
    "volumemute": "volumemute",
}

# Deny-by-default combos (Section 4: press_key / hotkey).
_DENIED_COMBOS = ("alt+f4", "win+l", "ctrl+alt+delete")


def media_control(action: str, level: int = None) -> str:
    """Press a system media key or set an exact volume percentage (0-100)."""
    clean = str(action or "").strip().lower().replace(" ", "").replace("_", "").replace("-", "")

    if level is not None or clean == "setvolume":
        try:
            target = max(0, min(100, int(level if level is not None else 50)))
        except (TypeError, ValueError):
            return "Invalid volume percentage."

        old_pause = pyautogui.PAUSE
        try:
            pyautogui.PAUSE = 0
            for _ in range(50):
                pyautogui.press("volumedown")
            time.sleep(0.1)
            for _ in range(target // 2):
                pyautogui.press("volumeup")
        finally:
            pyautogui.PAUSE = old_pause
        return f"Volume set to {target} percent."

    key = MEDIA_KEYS.get(clean)
    if not key:
        return f"Unsupported media action '{action}'."
    pyautogui.press(key)
    return f"Pressed '{clean}'."


def scroll(direction: str = "down", amount: int = 5) -> str:
    """Scroll the focused window up/down (Section 4)."""
    if safety.active_window_is_agent_terminal():
        return "Refused: Cherry's own terminal is focused."
    clean = str(direction or "").lower().strip()
    try:
        amount = max(1, min(30, int(amount)))
    except (TypeError, ValueError):
        amount = 5
    try:
        if clean in ("up", "pageup", "upward"):
            pyautogui.scroll(amount)
        elif clean in ("down", "pagedown", "downward", ""):
            pyautogui.scroll(-amount)
        else:
            return f"Unsupported scroll direction '{direction}'."
        time.sleep(0.2)
        return f"Scrolled {clean or 'down'} by {amount}."
    except Exception as exc:
        return f"Scroll failed: {exc}"


def press_key(key: str) -> str:
    """Press a single key, with terminal guard and denied-combo checks."""
    k = str(key or "").strip().lower()
    if not k:
        return "Please tell me which key to press."
    if k in _DENIED_COMBOS:
        return f"Refused: '{k}' is blocked by Cherry's safety rules."
    if safety.active_window_is_agent_terminal():
        return "Refused: Cherry's own terminal is focused."
    try:
        pyautogui.press(k)
        time.sleep(0.1)
        return f"Pressed {k}."
    except Exception as exc:
        return f"Key press failed: {exc}"


def hotkey(keys) -> str:
    """Press a key combination (list like ["ctrl", "c"] or "ctrl+c")."""
    if isinstance(keys, str):
        parts = [p.strip().lower() for p in keys.replace("+", " ").split() if p.strip()]
    else:
        parts = [str(k).strip().lower() for k in (keys or []) if str(k).strip()]
    if not parts:
        return "Please tell me which keys to press."
    combo = "+".join(parts)
    if combo in _DENIED_COMBOS:
        return f"Refused: '{combo}' is blocked by Cherry's safety rules."
    if safety.active_window_is_agent_terminal():
        return "Refused: Cherry's own terminal is focused."
    try:
        pyautogui.hotkey(*parts)
        time.sleep(0.1)
        return f"Pressed {combo}."
    except Exception as exc:
        return f"Hotkey failed: {exc}"


def stop_task() -> str:
    """P-08 / B-4: set the global STOP_EVENT; the agent loop halts at the
    next step boundary and long tools abort between sub-operations."""
    safety.STOP_EVENT.set()
    log.info("[TOOL] stop_task requested by the model.")
    return "Stop requested. The current task halts at the next step."

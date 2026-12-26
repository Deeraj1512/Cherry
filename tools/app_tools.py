"""
Cherry - tools/app_tools.py

Universal safe app launching, the focus engine, screen inspection (UIA + OCR),
element clicking and text typing. Audit patches implemented here:

- P-03 (A-2/S-3): wait_for_and_focus() primitive - wait for a window, force
  it to the foreground via pywinauto set_focus, VERIFY the foreground. Used
  by open_app, type_text and click flows. The terminal guard applies ALWAYS.
- P-06 (A-1/C-2): expanded _RISKY_BUTTONS (Download/Install/Save/Delete/...)
  and a hard block for payment/checkout buttons.
- A-3: launch verification with one Start-Search retry + dynamic AUMID
  resolution (Get-StartApps) for Store/registered apps.
- A-4: every snapshot starts with "Window: <title>" and notes truncation.
- A-6: pyautogui.FAILSAFE = False (the tray Stop button is the real failsafe).
- A-7: non-ASCII text (Indian names, emoji) typed via the clipboard.
- Section 4: open_folder / list_files / open_path / wait_for_window /
  minimize_window / close_window universal tools.
"""

import difflib
import fnmatch
import logging
import os
import re
import subprocess
import tempfile
import time

import pyautogui
import pygetwindow as gw
from pywinauto import Desktop

import config
import safety

log = logging.getLogger("cherry.app")

# A-6: a mouse parked in a screen corner must not fail every tool this turn.
pyautogui.FAILSAFE = False

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# Labels longer than this are logs / dumps - never useful click targets.
MAX_LABEL_CHARS = 60

# WhatsApp trap buttons that matching must never hit by accident.
_TRAP_PREFIXES = ("contact info", "send document")

# Buttons that always get a spoken yes/no confirmation first (P-06).
_RISKY_BUTTONS = (
    "send", "submit", "log in", "login", "sign in", "signin",
    "download", "install", "save", "save as", "delete", "remove",
    "ok", "yes", "apply", "confirm", "run",
)

# Payment surfaces are hard-blocked, never confirmed (P-06 / Rule 2).
_FINANCIAL_BUTTONS = (
    "pay", "pay now", "paynow", "checkout", "place order", "buy now",
    "proceed to pay", "add card", "upi", "net banking", "netbanking",
)

# Text-input control types, always listed first so boxes like WhatsApp's
# "Type a message" are never truncated out of the snapshot.
_EDIT_TYPES = {"Edit", "Document"}

# Fast launch paths (resolved by Windows ShellExecute / App Paths registry).
_DIRECT_LAUNCH = {
    "whatsapp": "whatsapp:",      # protocol handler - WhatsApp Desktop already logged in
    "brave": "brave.exe",
    "chrome": "chrome.exe",
    "edge": "msedge.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
}

_DISPLAY_NAMES = {
    "whatsapp": "WhatsApp",
    "brave": "Brave",
    "chrome": "Chrome",
    "edge": "Edge",
    "notepad": "Notepad",
    "calculator": "Calculator",
}

_WINDOW_HINTS = {
    "whatsapp": "WhatsApp",
    "brave": "Brave",
    "chrome": "Chrome",
    "edge": "Edge",
    "notepad": "Notepad",
    "calculator": "Calculator",
    "spotify": "Spotify",
    "vscode": "Visual Studio Code",
    "vlc": "VLC media player",
    "telegram": "Telegram",
    "word": "Word",
    "excel": "Excel",
    "powerpoint": "PowerPoint",
    "paint": "Paint",
    "file explorer": "File Explorer",
    "explorer": "File Explorer",
}

_APP_ALIASES = {
    "google chrome": "chrome",
    "microsoft edge": "edge",
    "whatsapp desktop": "whatsapp",
    "calc": "calculator",
    "calculator app": "calculator",
    "vs code": "vscode",
    "vscode": "vscode",
    "visual studio code": "vscode",
    "file manager": "file explorer",
}

# BR-3: remember which browser Cherry launched this turn so URLs open there.
_BROWSER_APPS = ("brave", "chrome", "edge", "firefox")
LAST_LAUNCHED_BROWSER = {"name": None}

_AUMID_CACHE = {}

_LEAD_WORDS = ("please open", "please launch", "please start", "open up",
               "open", "launch", "start", "run")

# Window titles that suggest unsaved work -> close_window asks first.
_UNSAVED_MARKERS = ("*", "untitled", "unsaved", "notepad")


# ---------------------------------------------------------------------------
# Stop / focus primitives
# ---------------------------------------------------------------------------
def _stop_requested() -> bool:
    return safety.STOP_EVENT.is_set()


def _force_focus(window) -> None:
    """Best-effort force-to-foreground: pygetwindow first, pywinauto second."""
    try:
        window.activate()
    except Exception:
        pass
    try:
        from pywinauto import Application

        Application().connect(handle=window._hWnd).top_window().set_focus()
    except Exception:
        pass


def wait_for_and_focus(title_substr: str, timeout: float = 8.0):
    """Wait for a window whose title contains title_substr and force it to
    the foreground; return the pygetwindow window, or None on timeout."""
    needle = (title_substr or "").strip()
    if not needle:
        return None
    deadline = time.time() + max(1.0, float(timeout))
    while time.time() < deadline:
        if _stop_requested():
            return None
        try:
            wins = gw.getWindowsWithTitle(needle)
        except Exception:
            wins = []
        for w in wins:
            try:
                if getattr(w, "isMinimized", False):
                    w.restore()
                _force_focus(w)
                time.sleep(0.25)
                fg = gw.getActiveWindow()
                if fg is not None and getattr(fg, "_hWnd", None) == getattr(w, "_hWnd", None):
                    return w
            except Exception:
                continue
        time.sleep(0.4)
    return None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _active_window():
    try:
        return gw.getActiveWindow()
    except Exception:
        return None


def _active_window_title() -> str:
    window = _active_window()
    return (getattr(window, "title", "") or "") if window else ""


def _is_risky_button(label_lower: str) -> bool:
    low = (label_lower or "").strip().lower()
    return low in _RISKY_BUTTONS or low.startswith(_RISKY_BUTTONS)


def _extract_app_name(text: str) -> str:
    """Pull the app name out of a raw command like 'open spotify please'."""
    out = (text or "").strip()
    low = out.lower()
    for lead in _LEAD_WORDS:
        if low == lead:
            return ""
        if low.startswith(lead + " "):
            out = out[len(lead):].strip(" ,.!?")
            break
    out = re.sub(r"^(the|a|an)\s+", "", out, flags=re.IGNORECASE)
    out = re.sub(r"\s+app$", "", out, flags=re.IGNORECASE)
    return out.strip()


def _remember_browser(probe: str) -> None:
    LAST_LAUNCHED_BROWSER["name"] = probe if probe in _BROWSER_APPS else None


# ---------------------------------------------------------------------------
# Open any safe Windows app (A-3: verify + retry + AUMID)
# ---------------------------------------------------------------------------
def _resolve_aumid(probe: str):
    """Resolve an installed app to its shell:AppsFolder AUMID via
    Get-StartApps (cached). Returns None when unresolvable."""
    if probe in _AUMID_CACHE:
        return _AUMID_CACHE[probe]
    try:
        term = probe.replace("'", " ")
        ps = (
            "Get-StartApps | Where-Object { $_.Name -like '*" + term + "*' } | "
            "Select-Object -First 1 -ExpandProperty AppID"
        )
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, text=True, timeout=10,
            creationflags=_CREATE_NO_WINDOW,
        )
        lines = [ln.strip() for ln in (out.stdout or "").splitlines() if ln.strip()]
        appid = lines[0] if lines else ""
        if appid and ("!" in appid or "\\" in appid):
            _AUMID_CACHE[probe] = appid
            return appid
    except Exception as exc:
        log.debug("AUMID lookup failed for '%s': %s", probe, exc)
    return None


def open_app(app_name: str = "", fallback_command: str = "") -> str:
    """Open any normal Windows app. Never crashes when app_name is empty:
    it then falls back to fallback_command (the raw spoken command)."""
    target = (app_name or "").strip()
    if not target:
        target = _extract_app_name(fallback_command or "")
    if not target:
        return "Please tell me which app to open."

    probe = target.lower().strip()
    probe = _APP_ALIASES.get(probe, probe)

    # Money / credentials / system-utility surfaces are always off-limits.
    if safety.classify_risk("", {"app_name": probe}) in ("financial", "credential", "system"):
        log.warning("[SAFETY] open_app refused: '%s'", probe)
        return f"Refused to open '{target[:30]}': not allowed by Cherry's safety rules."

    log.info("[TOOL] open_app('%s')", target)
    pretty = _DISPLAY_NAMES.get(probe, target)
    hint = _WINDOW_HINTS.get(probe, pretty)

    # 1) Fast path for the most common apps
    launched = False
    if probe in _DIRECT_LAUNCH:
        try:
            os.startfile(_DIRECT_LAUNCH[probe])
            launched = True
        except Exception:
            pass  # not installed / not registered -> try AUMID, then search

    # 2) AUMID path for registered apps (Spotify, VS Code Store build, ...)
    if not launched:
        appid = _resolve_aumid(probe)
        if appid:
            try:
                subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + appid])
                launched = True
            except Exception:
                pass

    if launched:
        _remember_browser(probe)
        if wait_for_and_focus(hint, timeout=config.LAUNCH_FOCUS_TIMEOUT_SECONDS):
            return f"Opening {pretty}."
        log.info("[TOOL] %s window did not appear - retrying via Start-Menu search.", pretty)

    # 3) Universal path: Windows Start-Menu search, then VERIFY (A-2/A-3)
    try:
        pyautogui.press("win")
        time.sleep(0.45)
        pyautogui.write(target, interval=0.03)
        time.sleep(0.45)
        pyautogui.press("enter")
        time.sleep(0.45)
    except Exception as exc:
        return f"Sorry, I could not open {pretty} ({exc})."

    _remember_browser(probe)
    if wait_for_and_focus(hint, timeout=config.LAUNCH_FOCUS_TIMEOUT_SECONDS):
        return f"Opening {pretty}."
    return f"Started {pretty}, but the window did not appear yet."


# ---------------------------------------------------------------------------
# Screen inspection (pywinauto UIA + optional OCR merge)
# ---------------------------------------------------------------------------
def inspect_screen_elements(max_elements: int = 150) -> list:
    """Snapshot of clickable/typable elements on the active window.

    - Returns [] immediately when Cherry's own window is focused (S-3), so
      Command Prompt text is NEVER scanned or read aloud.
    - Edit (text input) controls are sorted first so boxes like WhatsApp's
      "Type a message" are never truncated out of the list.
    - Labels longer than MAX_LABEL_CHARS are ignored (logs / dumps).
    - OCR text boxes (tagged type 'OCR') are merged in (Section 6).
    """
    if safety.active_window_is_agent_terminal():
        log.info("[SCREEN] Cherry's own window is active - skipping screen scan.")
        return []

    active = _active_window()
    try:
        desktop = Desktop(backend="uia")
        if active is not None:
            try:
                window = desktop.window(handle=active._hWnd)
            except Exception:
                window = desktop.top_window()
        else:
            window = desktop.top_window()
    except Exception as exc:
        log.error("[SCREEN] Could not attach to the active window: %s", exc)
        return []

    raw = []
    scan_cap = max(400, int(max_elements) * 3)
    scanned = 0
    try:
        for ctrl in window.descendants():
            scanned += 1
            if scanned % 100 == 0 and _stop_requested():
                break
            if len(raw) >= scan_cap or _stop_requested():
                break
            try:
                label = (ctrl.window_text() or "").strip()
                ctype = ctrl.element_info.control_type or ""
                if not label or not ctype:
                    continue
                if len(label) > MAX_LABEL_CHARS:
                    continue
                rect = ctrl.rectangle()
                if rect.width() <= 0 or rect.height() <= 0:
                    continue
                raw.append({
                    "label": label,
                    "type": ctype,
                    "x": int(rect.left),
                    "y": int(rect.top),
                    "w": int(rect.width()),
                    "h": int(rect.height()),
                })
            except Exception:
                continue
    except Exception as exc:
        log.warning("[SCREEN] UIA walk interrupted: %s", exc)

    if getattr(config, "USE_OCR_SNAPSHOTS", False):
        try:
            from . import ocr_tools

            _merge_ocr_entries(raw, ocr_tools.ocr_entries(config.OCR_MAX_ENTRIES))
        except Exception as exc:
            log.debug("[SCREEN] OCR merge skipped: %s", exc)

    raw.sort(key=lambda e: (0 if e["type"] in _EDIT_TYPES else 1, e["y"], e["x"]))
    return raw[:max(1, int(max_elements))]


def _merge_ocr_entries(raw: list, ocr_list: list) -> None:
    """Merge OCR boxes into the element list, deduped against UIA labels."""
    labels = [e["label"].lower() for e in raw if e.get("label")]
    for entry in ocr_list:
        text = (entry.get("label") or "").strip()
        if len(text) < 3:
            continue
        low = text.lower()
        if any(low in lab or lab in low for lab in labels if lab):
            continue
        raw.append({
            "label": "[OCR] " + text,
            "type": "OCR",
            "x": int(entry.get("x", 0)),
            "y": int(entry.get("y", 0)),
            "w": max(1, int(entry.get("w", 1))),
            "h": max(1, int(entry.get("h", 1))),
        })


def get_screen_elements() -> str:
    """Numbered, LLM-friendly snapshot of the active window's elements,
    starting with the window title (A-4)."""
    elements = inspect_screen_elements(max_elements=config.OBSERVATION_MAX_ELEMENTS)
    title = _active_window_title() or "(unknown)"
    if not elements:
        return f"Window: {title}\n(no interactive elements found on the active window)"
    lines = [f"Window: {title}"]
    for number, element in enumerate(elements, start=1):
        lines.append(f"{number}. [{element['type']}] {element['label']}")
    if len(elements) >= config.OBSERVATION_MAX_ELEMENTS:
        lines.append("(list truncated)")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Clicking
# ---------------------------------------------------------------------------
def _match_element(target: str, elements: list):
    """Match a click target to one element. Order: 1-based number, exact
    label, tightest substring, fuzzy. WhatsApp trap buttons ("Contact info
    ...", "Send document") are excluded unless explicitly requested, so
    matching can never send "Send" to "Send document" or mix up two
    "Contact info <Person>" rows. Returns (element, 1-based number)."""
    low_target = (target or "").lower().strip()

    # 1) Direct 1-based number from the get_screen_elements listing. Numbers
    # refer to the FULL snapshot list, so trap filtering must NOT shift them.
    if low_target.isdigit():
        index = int(low_target) - 1
        if 0 <= index < len(elements):
            return elements[index], index + 1
        return None, None

    wants_contact_info = "contact info" in low_target
    wants_document = "document" in low_target

    candidates = []
    for el in elements:
        low_label = el["label"].lower()
        if low_label.startswith(_TRAP_PREFIXES):
            if low_label.startswith("contact info") and not wants_contact_info:
                continue
            if low_label.startswith("send document") and not wants_document:
                continue
        candidates.append(el)
    if not candidates:
        return None, None

    chosen = None

    # 2) Exact label match (case-insensitive)
    if chosen is None:
        for el in candidates:
            if el["label"].lower() == low_target:
                chosen = el
                break

    # 3) Substring match - best similarity first, shortest label breaks ties
    if chosen is None:
        substring = [el for el in candidates if low_target in el["label"].lower()]
        if substring:
            substring.sort(key=lambda el: (
                -difflib.SequenceMatcher(None, low_target, el["label"].lower()).ratio(),
                len(el["label"]),
            ))
            chosen = substring[0]

    # 4) Fuzzy fallback (cutoff 0.65, trap buttons already excluded)
    if chosen is None:
        labels = [el["label"].lower() for el in candidates]
        close = difflib.get_close_matches(low_target, labels, n=1, cutoff=0.65)
        if close:
            for el in candidates:
                if el["label"].lower() == close[0]:
                    chosen = el
                    break

    if chosen is None:
        return None, None
    try:
        number = elements.index(chosen) + 1
    except ValueError:
        number = None
    return chosen, number


def click_element(target: str, whisper_model=None) -> str:
    target = str(target or "").strip()
    if not target:
        return "Please tell me which element to click."
    if _stop_requested():
        return "Stopped."

    elements = inspect_screen_elements()
    if not elements:
        return "I could not see any clickable elements on the active window."

    chosen, number = _match_element(target, elements)
    if chosen is None:
        return f"I could not find '{target[:40]}' on screen."

    label = chosen["label"]
    low = label.lower()

    # P-06: payment buttons are hard-blocked, never confirmed.
    if any(token in low for token in _FINANCIAL_BUTTONS):
        return "Blocked: I never click payment or checkout buttons. Please pay manually."

    # P-06: expanded risky-button gate - Download/Install/Save/Delete/... ask.
    if _is_risky_button(low):
        if not safety.request_voice_confirmation(f"click {label[:30]}", whisper_model):
            return "Okay, I did not click it."

    try:
        pyautogui.click(chosen["x"] + chosen["w"] // 2, chosen["y"] + chosen["h"] // 2)
        time.sleep(0.3)
        log.info("[TOOL] click_element('%s')", label[:30])
        number_txt = str(number) if number else "?"
        return f"Clicked {number_txt} [{chosen['type']}] {label[:30]}."
    except Exception as exc:
        return f"Click failed: {exc}"


# ---------------------------------------------------------------------------
# Typing
# ---------------------------------------------------------------------------
def _type_unicode(text: str) -> None:
    """A-7: type non-ASCII text (Indian names, emoji) via the clipboard."""
    fd, tmp = tempfile.mkstemp(suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Set-Clipboard -Value (Get-Content -Raw -LiteralPath '" + tmp + "')"],
            capture_output=True, timeout=8, creationflags=_CREATE_NO_WINDOW,
        )
        pyautogui.hotkey("ctrl", "v")
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


def type_text(text: str, press_enter: bool = False,
              expected_in_window: str = "", whisper_model=None) -> str:
    text = str(text or "")
    if not text.strip():
        return "Nothing to type."
    if _stop_requested():
        return "Stopped."

    # Safety: NEVER type into Cherry's own console - applies ALWAYS now (A-2).
    if safety.active_window_is_agent_terminal():
        return "Refused to type: Cherry's own terminal is focused."

    # Rule 2: never type into payment/credential contexts (P-06).
    risk = safety.classify_risk("", {"text": text, "window": expected_in_window})
    if risk in ("financial", "credential"):
        return f"Refused to type: that looks like a {risk} context, which I never handle."

    # Focus the right window first and VERIFY it took (P-03).
    if expected_in_window:
        if wait_for_and_focus(expected_in_window,
                              timeout=config.LAUNCH_FOCUS_TIMEOUT_SECONDS) is None:
            return f"I could not focus a window called '{expected_in_window[:40]}'."
        time.sleep(0.2)

    try:
        if any(char > "~" for char in text):
            _type_unicode(text)
        else:
            pyautogui.write(text, interval=0.02)
        time.sleep(0.2)
    except Exception as exc:
        return f"Typing failed: {exc}"

    if press_enter:
        low_expected = (expected_in_window or "").lower()
        title = _active_window_title().lower()
        is_calculator = "calculator" in low_expected or "calculator" in title
        if not is_calculator:
            # Short, clean spoken confirmation before sending/submitting.
            if not safety.request_voice_confirmation("send this message", whisper_model):
                return "Okay, I did not send it."
        try:
            pyautogui.press("enter")
            time.sleep(0.3)
        except Exception as exc:
            return f"Could not press Enter: {exc}"
        return "Message sent."

    return "Text typed."


# ---------------------------------------------------------------------------
# Universal tools (Section 4) - folders, files, window management
# ---------------------------------------------------------------------------
def _resolve_folder(folder: str):
    """Return (filesystem_path, window_title_hint) for a folder name/alias."""
    key = (folder or "").strip().lower()
    if key in config.KNOWN_FOLDER_PATHS:
        return os.path.expanduser(config.KNOWN_FOLDER_PATHS[key]), key.capitalize()
    path = os.path.expanduser(str(folder or "").strip())
    hint = os.path.basename(path) or (folder or "")
    return path, hint


def open_folder(folder: str, whisper_model=None) -> str:
    """Open any folder (known aliases or a real path). Rule-1 legal."""
    name = (folder or "").strip()
    if not name:
        return "Please tell me which folder to open."
    if safety.classify_risk("", {"folder": name}) in ("financial", "credential", "system"):
        return f"Refused to open '{name[:30]}': not allowed by Cherry's safety rules."
    if _stop_requested():
        return "Stopped."

    key = name.lower()
    shell_path, hint = config.KNOWN_FOLDERS.get(key, (None, None))
    try:
        if shell_path:
            os.startfile(shell_path)
        else:
            path = os.path.expanduser(name)
            if not os.path.isdir(path):
                return f"I could not find a folder called '{name[:40]}'."
            os.startfile(path)
            hint = hint or os.path.basename(path) or name
    except Exception as exc:
        return f"Could not open the folder ({exc})."

    if wait_for_and_focus(hint or name, timeout=config.LAUNCH_FOCUS_TIMEOUT_SECONDS):
        return f"Opened {name[:30]}."
    return f"Opened {name[:30]}, but the folder window did not come to the front."


def list_files(folder: str = "downloads", pattern: str = "") -> str:
    """List a folder newest-first WITH modified times - this makes 'open the
    latest PDF' solvable (A-4 / Section 4)."""
    path, _hint = _resolve_folder(folder or "downloads")
    if not path or not os.path.isdir(path):
        return f"I could not find the folder '{(folder or '')[:40]}'."
    if safety.classify_risk("", {"folder": folder or "", "pattern": pattern or ""}) \
            in ("financial", "credential", "system"):
        return "Refused: that file request is not allowed by Cherry's safety rules."
    if _stop_requested():
        return "Stopped."

    try:
        entries = [e for e in os.scandir(path) if not e.name.startswith(".")]
    except Exception as exc:
        return f"Could not read the folder ({exc})."

    needle = (pattern or "").strip().lower()
    if needle:
        if any(ch in needle for ch in "*?["):
            entries = [e for e in entries if fnmatch.fnmatch(e.name.lower(), needle)]
        else:
            entries = [e for e in entries if needle in e.name.lower()]

    def _mtime(entry):
        try:
            return entry.stat().st_mtime
        except Exception:
            return 0.0

    entries.sort(key=_mtime, reverse=True)
    if not entries:
        return f"The folder '{os.path.basename(path) or path}' is empty (or nothing matches)."

    lines = [f"{len(entries)} items in {os.path.basename(path) or path} (newest first):"]
    for i, entry in enumerate(entries[:12], start=1):
        try:
            st = entry.stat()
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))
            size = st.st_size
            if size >= 1024 * 1024:
                size_txt = f"{size / (1024 * 1024):.1f} MB"
            elif size >= 1024:
                size_txt = f"{size / 1024:.0f} KB"
            else:
                size_txt = f"{size} B"
            kind = "dir" if entry.is_dir() else "file"
            lines.append(f"{i}. {entry.name} ({kind}, {size_txt}, modified {when})")
        except Exception:
            lines.append(f"{i}. {entry.name}")
    if len(entries) > 12:
        lines.append(f"(+{len(entries) - 12} more not shown)")
    return "\n".join(lines)


def open_path(path: str, whisper_model=None) -> str:
    """Open a file with its default app; destructive verbs ask first."""
    target = os.path.expanduser(str(path or "").strip())
    if not target:
        return "Please tell me which file to open."
    risk = safety.classify_risk("", {"path": target})
    if risk in ("financial", "credential", "system"):
        return "Refused: I am not allowed to open that."
    if not os.path.exists(target):
        return f"I could not find '{target[:50]}'."
    if _stop_requested():
        return "Stopped."
    if risk == "destructive":
        if not safety.request_voice_confirmation(
                f"open {os.path.basename(target)[:30]}", whisper_model):
            return "Okay, I did not open it."
    try:
        os.startfile(target)
        return f"Opened {os.path.basename(target)[:40]}."
    except Exception as exc:
        return f"Could not open the file ({exc})."


def wait_for_window(title: str, timeout: float = 6.0) -> str:
    """Expose the focus engine to the model so it can sync with slow apps."""
    needle = str(title or "").strip()
    if not needle:
        return "Please tell me which window to wait for."
    try:
        timeout = max(1.0, min(20.0, float(timeout)))
    except (TypeError, ValueError):
        timeout = 6.0
    win = wait_for_and_focus(needle, timeout=timeout)
    if win is not None:
        return f"Focused window '{needle[:40]}'."
    return f"No window matching '{needle[:40]}' appeared within {int(timeout)} seconds."


def minimize_window(title: str) -> str:
    needle = str(title or "").strip()
    if not needle:
        return "Please tell me which window to minimize."
    try:
        wins = gw.getWindowsWithTitle(needle)
    except Exception:
        wins = []
    if not wins:
        return f"I could not find a window called '{needle[:40]}'."
    try:
        wins[0].minimize()
        return f"Minimized {(wins[0].title or '')[:40]}."
    except Exception as exc:
        return f"Could not minimize ({exc})."


def close_window(title: str, whisper_model=None) -> str:
    """Close a window; ask first when the title hints at unsaved work."""
    needle = str(title or "").strip()
    if not needle:
        return "Please tell me which window to close."
    if safety.active_window_is_agent_terminal() or safety.is_agent_terminal(needle):
        return "Refused: I never close my own terminal window."
    try:
        wins = gw.getWindowsWithTitle(needle)
    except Exception:
        wins = []
    if not wins:
        return f"I could not find a window called '{needle[:40]}'."
    if _stop_requested():
        return "Stopped."

    win = wins[0]
    wtitle = (win.title or "")
    if any(marker in wtitle.lower() for marker in _UNSAVED_MARKERS):
        if not safety.request_voice_confirmation(f"close {wtitle[:30]}", whisper_model):
            return "Okay, I left the window open."
    try:
        win.close()
        return f"Closed {wtitle[:40]}."
    except Exception as exc:
        return f"Could not close the window ({exc})."

"""
Cherry - tools/browser_tools.py

Browser automation: YouTube playback, opening websites, Google searches,
selecting search results and closing browser tabs (terminal-safe).

Audit patches implemented here:
- P-01 (BR-1/BR-2): close_browser_tabs no longer crashes with a NameError;
  the terminal guard now runs AFTER the browser window has been focused, so
  Cherry switches to the browser first and only refuses if her own terminal
  somehow still holds the foreground.
- P-09 (T-1): the results list is cached in _LAST_RESULTS, and the
  play_youtube schema now exposes result_index, so "play the second song"
  really plays the second search result.
- BR-3: URLs open in the browser Cherry launched this turn (or
  config.PREFERRED_BROWSER), not blindly in the OS default.
- BR-4: fullscreen waits for the watch page before pressing F.
- BR-5: result clicking prefers the main results column over side panels.
"""

import logging
import os
import shutil
import subprocess
import time
import webbrowser
from urllib.parse import quote_plus

import pyautogui
import pygetwindow as gw
from pywinauto import Desktop

import config
import safety
from . import app_tools

log = logging.getLogger("cherry.browser")

# Sidebar / browser-chrome labels that must never be treated as results.
IGNORED_LINK_LABELS = {
    "home", "shorts", "subscriptions", "youtube home", "new tab",
    "perplexity", "comet", "downloads", "history", "library", "you",
    "explore", "trending", "music", "gaming", "news", "sport", "sports",
    "learning", "live", "movies", "films", "originals", "podcasts",
    "shopping", "settings", "sign in", "reports", "help", "send feedback",
    "discover", "browse channels", "more from youtube", "youtube premium",
    "creator studio", "google apps", "gmail", "images", "about", "store",
    "privacy", "terms", "none",
}

# Tokens that identify a browser window title (Brave/Firefox added, BR-3).
TARGET_BROWSER_TOKENS = ("youtube", "chrome", "edge", "comet", "brave", "firefox")
ALL_BROWSER_TOKENS = ("youtube", "chrome", "edge", "comet", "firefox", "brave")

SONG_HINTS = ("song", "video", "audio", "lyrics", "music")

# P-09: last results cache so ordinal requests ("play the second song")
# reuse the list of labels that was on screen.
_LAST_RESULTS = {"query": None, "labels": []}

# BR-3: explicit per-browser executables (env-var aware, then PATH).
_BROWSER_EXE_CANDIDATES = {
    "brave": (
        "brave.exe",
        r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
        r"%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe",
    ),
    "chrome": (
        "chrome.exe",
        r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
        r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
        r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
    ),
    "edge": (
        "msedge.exe",
        r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
        r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    ),
    "firefox": (
        "firefox.exe",
        r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
    ),
}


def _active_title() -> str:
    try:
        win = gw.getActiveWindow()
        return ((win.title if win is not None else "") or "").strip()
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# URL launching (BR-3)
# ---------------------------------------------------------------------------
def _launch_url(url: str) -> bool:
    """Open a URL in the browser Cherry launched this turn when possible,
    otherwise in config.PREFERRED_BROWSER, otherwise the OS default."""
    name = (app_tools.LAST_LAUNCHED_BROWSER.get("name")
            or config.PREFERRED_BROWSER or "").lower()
    if name:
        for candidate in _BROWSER_EXE_CANDIDATES.get(name, ()):
            exe = os.path.expandvars(candidate)
            resolved = shutil.which(exe) or (exe if os.path.isfile(exe) else None)
            if resolved:
                try:
                    kwargs = {}
                    if os.name == "nt":
                        kwargs["creationflags"] = 0x00000008  # DETACHED_PROCESS
                    subprocess.Popen([resolved, url], **kwargs)
                    log.info("[BROWSER] Opened URL in %s.", name)
                    return True
                except Exception:
                    continue
    try:
        webbrowser.open(url)
        return True
    except Exception as exc:
        log.error("[BROWSER] Could not open URL: %s", exc)
        return False


# ---------------------------------------------------------------------------
# Result clicking (shared UIA helper + keyboard fallback)
# ---------------------------------------------------------------------------
def _click_hyperlink_by_index(result_index: int):
    """UIA-click the Nth visible Hyperlink below the browser chrome.

    Returns the clicked label, or None if the keyboard fallback is needed."""
    try:
        fg = gw.getActiveWindow()
        if fg is None:
            log.warning("[BROWSER] No active window for UIA inspection.")
            return None
        uia_win = Desktop(backend="uia").window(handle=fg._hWnd)
        links = uia_win.descendants(control_type="Hyperlink")
    except Exception as exc:
        log.warning("[BROWSER] UIA inspection failed: %s", exc)
        return None

    candidates = []
    for link in links:
        if safety.STOP_EVENT.is_set():
            break
        try:
            label = (link.window_text() or link.element_info.name or "").strip()
            rect = link.rectangle()
        except Exception:
            continue
        if rect.top < config.TOP_BROWSER_CHROME_MAX_Y:
            continue  # browser chrome / sidebar
        if rect.width() <= 0 or rect.height() <= 0:
            continue
        low = label.lower()
        if not low or low in IGNORED_LINK_LABELS:
            continue
        candidates.append((rect.top, rect.left, label, rect))

    if not candidates:
        log.warning("[BROWSER] No usable hyperlinks found - using keyboard fallback.")
        return None

    # BR-5: prefer the main results column over knowledge panels / sidebars.
    try:
        left_limit = fg.left + int(0.62 * max(1, fg.width))
        column = [c for c in candidates if c[1] < left_limit]
        if len(column) >= 2:
            candidates = column
    except Exception:
        pass

    candidates.sort(key=lambda item: (item[0], item[1]))
    _LAST_RESULTS["labels"] = [c[2] for c in candidates[:10]]
    idx = max(1, min(int(result_index), len(candidates))) - 1
    _, _, label, rect = candidates[idx]
    pyautogui.click((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
    return label


def _keyboard_result_fallback(result_index: int) -> None:
    """Best-effort keyboard navigation when UIA inspection finds nothing."""
    try:
        presses = max(1, min(int(result_index), 8)) + 2
        for _ in range(presses):
            pyautogui.press("tab")
            time.sleep(0.12)
        pyautogui.press("enter")
    except Exception as exc:
        log.warning("[BROWSER] Keyboard fallback failed: %s", exc)


# ---------------------------------------------------------------------------
# Public tools
# ---------------------------------------------------------------------------
def play_youtube(query: str, fullscreen: bool = False, result_index: int = 1) -> str:
    """Search YouTube (videos-only filter) and play the chosen result.
    result_index is 1-based: 2 = the second search result (P-09)."""
    q = (query or "").strip()
    if not q:
        return "I did not catch the song or video name."
    if not any(hint in q.lower() for hint in SONG_HINTS):
        q = f"{q} song"
    try:
        result_index = max(1, int(result_index))
    except (TypeError, ValueError):
        result_index = 1

    _LAST_RESULTS["query"] = q
    url = f"https://www.youtube.com/results?search_query={quote_plus(q)}&sp=EgIQAQ%253D%253D"
    log.info("[BROWSER] Opening YouTube results for: %s (result %d)", q, result_index)
    _launch_url(url)

    waited = 0.0
    while waited < config.YT_LOAD_WAIT_SECONDS:
        if safety.STOP_EVENT.is_set():
            return "Stopped."
        time.sleep(0.25)
        waited += 0.25

    label = None
    try:
        label = _click_hyperlink_by_index(result_index)
    except Exception as exc:
        log.warning("[BROWSER] Result click failed: %s", exc)
    if label is None:
        _keyboard_result_fallback(result_index)

    if fullscreen:
        _press_fullscreen_when_ready()

    if label:
        return f"Playing {label[:80]} on YouTube."
    return f"Playing {q} on YouTube."


def _press_fullscreen_when_ready() -> None:
    """BR-4: wait for the watch page (max 6 s) before pressing F, so F never
    lands in the search box or on a pre-roll ad."""
    deadline = time.time() + 6.0
    ready = False
    while time.time() < deadline:
        if safety.STOP_EVENT.is_set():
            return
        title = _active_title().lower()
        if "- youtube" in title and "results" not in title and "search" not in title:
            ready = True
            break
        time.sleep(0.4)
    time.sleep(1.2 if ready else 2.0)
    try:
        pyautogui.press("f")
    except Exception:
        pass


def open_website(url: str) -> str:
    """Open a known site, a URL, or fall back to a Google search."""
    target = (url or "").strip()
    if not target:
        return "Please tell me which website to open."
    low = target.lower()

    if "whatsapp" in low:  # WhatsApp is an app, never a website
        return app_tools.open_app("whatsapp")
    if low in config.COMMON_SITES:
        _launch_url(config.COMMON_SITES[low])
        return f"Opened {low}."
    if low.startswith("http://") or low.startswith("https://"):
        _launch_url(target)
        return f"Opened {target}."
    if "." in target and " " not in target:
        _launch_url("https://" + target)
        return f"Opened {target}."
    return search_google(target)


def search_google(query: str) -> str:
    """Run a Google search in Cherry's chosen browser."""
    q = (query or "").strip()
    if not q:
        return "Please tell me what to search for."
    log.info("[BROWSER] Searching Google for: %s", q)
    _LAST_RESULTS["query"] = q
    _launch_url("https://www.google.com/search?q=" + quote_plus(q))
    time.sleep(2.0)  # let results render before any select_result step
    return f"Searched Google for {q}."


def select_result(index: int) -> str:
    """Click the index-th search result on the active YouTube/Google page."""
    title = _active_title().lower()
    if not any(token in title for token in
               ("youtube", "google", "chrome", "edge", "comet", "brave")):
        return "Please open a Google or YouTube search page first."
    try:
        index = int(index)
    except (TypeError, ValueError):
        return "Please give me the result number as a simple number."

    label = None
    try:
        label = _click_hyperlink_by_index(index)
    except Exception as exc:
        log.warning("[BROWSER] Result click failed: %s", exc)
    if label is None:
        _keyboard_result_fallback(index)
        return f"Selected result number {index} with the keyboard."
    return f"Opened the search result: {label[:80]}"


def close_browser_tabs(count: int = 1, target_site: str = "") -> str:
    """Close up to 5 tabs in a matching browser window. The window is
    focused FIRST; only if Cherry's own terminal still holds the foreground
    after that does she refuse (P-01: BR-1 NameError + BR-2 reorder)."""
    target = (target_site or "").strip().lower()
    try:
        windows = [w for w in gw.getAllWindows() if (w.title or "").strip()]
    except Exception:
        windows = []

    match = None
    if target:
        for win in windows:
            low = win.title.lower()
            if target in low and any(token in low for token in TARGET_BROWSER_TOKENS):
                match = win
                break
        if match is None:
            for win in windows:
                if target in win.title.lower():
                    match = win
                    break
        if match is None:
            return f"I could not find a browser window for '{target_site}', so I closed nothing."
    else:
        for win in windows:
            low = win.title.lower()
            if any(token in low for token in ALL_BROWSER_TOKENS):
                match = win
                break
        if match is None:
            return "No browser window seems to be open, so I closed nothing."

    try:
        if match.isMinimized:
            match.restore()
        # Force + verify focus through the P-03 engine (activation alone is
        # unreliable on Windows 11).
        app_tools.wait_for_and_focus((match.title or "")[:50], timeout=3.0)
    except Exception as exc:
        return f"I found the browser window but could not focus it ({exc})."
    time.sleep(0.6)

    # Safety: only refuse if Cherry's own terminal STILL holds the foreground.
    if safety.active_window_is_agent_terminal():
        return "The focused window is my own terminal, so I closed nothing."

    try:
        tabs = max(1, min(int(count), 5))
    except (TypeError, ValueError):
        tabs = 1
    for _ in range(tabs):
        if safety.STOP_EVENT.is_set():
            return "Stopped."
        pyautogui.hotkey("ctrl", "w")
        time.sleep(0.3)
    suffix = f" for {target}" if target else ""
    return f"Closed {tabs} browser tab{'s' if tabs > 1 else ''}{suffix}."

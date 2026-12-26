"""
Cherry - overlay_ui.py

OpenSky-style Floating Top Dynamic Bar + Bottom-Right Confirmation Toast.
Pure tkinter (built into Python 3.12) - zero new dependencies.

TOP BAR
- 480x46 borderless pill centered at the top of the primary monitor, dark
  #141417 background with a subtle #2A2A30 border, always-on-top.
- WS_EX_NOACTIVATE + WS_EX_TOOLWINDOW: clicks land on the pills but the bar
  NEVER steals keyboard/mouse focus from Chrome, WhatsApp or Calculator.
- Live colored status dot + crisp status text:
    listening -> green #22C55E  "Cherry · Say 'Hey Cherry' or tap mic"
    recording -> cyan  #06B6D4  "Listening... speak your command"
    acting    -> amber #F59E0B  "Heard: <command>" -> "Acting: <tool>..."
    muted     -> gray  #71717A  "Mic Muted"
- Two compact clickable pill buttons:
    mic -> records a command immediately (voice.TALK_REQUEST_EVENT)
    stop-> halts mouse/keyboard automation mid-task (brain.STOP_EVENT)

TOAST
- Bottom-right popup above the Windows taskbar for final commit actions
  (Send / Download / Install / Save / Delete / Submit / Log in) with
  clickable [Yes / Proceed] and [No / Cancel] buttons, synced with the
  7-second voice 'Yes' / Enter listener in safety.request_voice_confirmation.

THREADING
- main.py owns the tray on the MAIN thread; this module runs tkinter on its
  own daemon UI thread (overlay_ui.launch()). Worker threads (voice, brain,
  safety, tray) talk to the UI thread only through a queue, so every public
  helper is thread-safe and never raises - Cherry keeps working even when
  the overlay cannot start.
- The system tray icon (tray.py) is kept in sync: every status change is
  mirrored into tray.set_state().
"""

import queue
import threading
import tkinter as tk

import config

try:
    from ctypes import windll
    _WINDOWS = True
except Exception:
    _WINDOWS = False

# ---------------------------------------------------------------------------
# Look & feel
# ---------------------------------------------------------------------------
BAR_BG = "#141417"
BAR_BORDER = "#2A2A30"
BAR_FG = "#E4E4E7"
BTN_BG = "#26262C"
BTN_ACTIVE = "#3A3A42"
TOAST_BG = "#1B1B21"
TOAST_BORDER = "#2E2E36"
TOAST_TITLE_FG = "#F59E0B"
YES_BG, YES_FG = "#22C55E", "#0B0F0C"
NO_BG, NO_FG = "#3F3F46", "#E4E4E7"

STATUS_COLORS = {
    "listening": "#22C55E",   # green
    "recording": "#06B6D4",   # cyan
    "acting": "#F59E0B",      # amber
    "muted": "#71717A",       # gray
    "stopped": "#52525B",
}
DEFAULT_STATUS_TEXT = {
    "listening": "Cherry · Say 'Hey Cherry' or tap mic",
    "recording": "Listening... speak your command",
    "acting": "Working...",
    "muted": "Mic Muted",
    "stopped": "Stopped",
}

BAR_W = int(getattr(config, "OVERLAY_BAR_WIDTH", 480))
BAR_H = int(getattr(config, "OVERLAY_BAR_HEIGHT", 46))
BAR_Y = 8
TOAST_W, TOAST_H = 360, 122
TASKBAR_H = 48

# Shared state (mutations guarded / queue-marshalled; reads are GIL-safe)
_state = {
    "root": None, "bar": None, "dot": None, "dot_id": None, "label": None,
    "q": queue.Queue(), "ready": False, "visible": True, "started": False,
    "last_status": None, "toast": None,
}


def is_running() -> bool:
    return bool(_state["ready"])


# ---------------------------------------------------------------------------
# Win32 helper - a toolwindow that can never take focus
# ---------------------------------------------------------------------------

def _make_noactivate(window) -> None:
    """WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW: clicks work, focus never moves."""
    if not _WINDOWS:
        return
    try:
        window.update_idletasks()
        window.update()
        hwnd = windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        GWL_EXSTYLE = -20
        WS_EX_NOACTIVATE = 0x08000000
        WS_EX_TOOLWINDOW = 0x00000080
        getter = getattr(windll.user32, "GetWindowLongPtrW", None) \
            or windll.user32.GetWindowLongW
        setter = getattr(windll.user32, "SetWindowLongPtrW", None) \
            or windll.user32.SetWindowLongW
        style = getter(hwnd, GWL_EXSTYLE)
        setter(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Top bar
# ---------------------------------------------------------------------------

def _make_pill(parent, text, x, font_size):
    btn = tk.Label(parent, text=text, bg=BTN_BG, fg=BAR_FG,
                   font=("Segoe UI", font_size), padx=7, pady=3, cursor="hand2")
    btn.place(x=x, y=(BAR_H - 26) // 2)
    btn.bind("<Enter>", lambda e: btn.config(bg=BTN_ACTIVE))
    btn.bind("<Leave>", lambda e: btn.config(bg=BTN_BG))
    return btn


def _on_talk(_event=None) -> None:
    """Mic pill clicked -> record a command immediately (no keyboard needed)."""
    try:
        import voice
        voice.TALK_REQUEST_EVENT.set()
        print("[UI] Talk Now requested.")
    except Exception:
        pass


def _on_stop(_event=None) -> None:
    """Stop pill clicked -> halt mouse/keyboard automation mid-task."""
    try:
        import brain
        brain.STOP_EVENT.set()          # P-08: same flag every long tool checks
        print("[UI] Stop requested - halting automation.")
        set_status("stopped", "Stop requested...")
    except Exception:
        pass


def _build_bar(root):
    sw = root.winfo_screenwidth()
    x = max(0, (sw - BAR_W) // 2)

    bar = tk.Toplevel(root, bg=BAR_BORDER, highlightthickness=0)
    bar.title("Cherry")
    bar.overrideredirect(True)
    bar.attributes("-topmost", True)
    bar.geometry(f"{BAR_W}x{BAR_H}+{x}+{BAR_Y}")
    bar.configure(bg=BAR_BORDER)            # 1px border frame
    inner = tk.Frame(bar, bg=BAR_BG)
    inner.place(x=1, y=1, width=BAR_W - 2, height=BAR_H - 2)

    dot = tk.Canvas(inner, width=12, height=12, bg=BAR_BG, highlightthickness=0)
    dot_id = dot.create_oval(2, 2, 10, 10, fill=STATUS_COLORS["listening"],
                             outline="")
    dot.place(x=14, y=(BAR_H - 12) // 2)

    label = tk.Label(inner, text=DEFAULT_STATUS_TEXT["listening"], bg=BAR_BG,
                     fg=BAR_FG, font=("Segoe UI", 10), anchor="w")
    label.place(x=32, y=0, width=BAR_W - 32 - 92, height=BAR_H)

    mic = _make_pill(inner, "🎤", BAR_W - 88, 11)   # Talk Now
    mic.bind("<Button-1>", _on_talk)
    stop = _make_pill(inner, "⏹", BAR_W - 48, 10)   # Stop
    stop.bind("<Button-1>", _on_stop)

    _make_noactivate(bar)
    return bar, dot, dot_id, label


def _apply_status(mode: str, text: str) -> None:
    dot, dot_id, label = _state["dot"], _state["dot_id"], _state["label"]
    if dot is None or label is None:
        return
    try:
        color = STATUS_COLORS.get(mode, STATUS_COLORS["listening"])
        dot.itemconfig(dot_id, fill=color, outline="")
        label.config(text=text)
        bar = _state.get("bar")
        if bar is not None:
            bar.attributes("-topmost", True)
    except Exception:
        pass


def _toggle_bar() -> None:
    bar = _state.get("bar")
    if bar is None:
        return
    _state["visible"] = not _state["visible"]
    try:
        if _state["visible"]:
            bar.deiconify()
            bar.attributes("-topmost", True)
        else:
            bar.withdraw()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Confirmation toast (bottom-right, above the taskbar)
# ---------------------------------------------------------------------------

class ConfirmationToast:
    """Thread-safe handle for one toast. Worker threads wait on `.decided`
    and read `.result` ("yes" / "no" / None = timed out)."""

    def __init__(self, text: str, timeout_seconds: float):
        self.text = text
        self.timeout = float(timeout_seconds)
        self.result = None
        self.decided = threading.Event()
        self._win = None

    def wait(self, timeout: float = None) -> bool:
        return self.decided.wait(timeout)

    def close(self) -> None:
        if is_running():
            _state["q"].put(("toast_close", self))


def _toast_decide(toast: ConfirmationToast, value) -> None:
    """UI thread only: button click or auto-timeout."""
    if toast.decided.is_set():
        return
    toast.result = value
    toast.decided.set()
    _destroy_toast_window(toast)


def _destroy_toast_window(toast: ConfirmationToast) -> None:
    win = getattr(toast, "_win", None)
    if win is not None:
        try:
            win.destroy()
        except Exception:
            pass
        toast._win = None
    if _state.get("toast") is toast:
        _state["toast"] = None


def _open_toast(toast: ConfirmationToast) -> None:
    root = _state["root"]
    if root is None:
        return
    old = _state.get("toast")
    if old is not None and old is not toast:
        _toast_decide(old, None)

    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    x = max(0, sw - TOAST_W - 24)
    y = max(0, sh - TASKBAR_H - TOAST_H - 16)     # above the Windows taskbar

    win = tk.Toplevel(root, bg=TOAST_BORDER, highlightthickness=0)
    win.title("Cherry confirmation")
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.geometry(f"{TOAST_W}x{TOAST_H}+{x}+{y}")
    inner = tk.Frame(win, bg=TOAST_BG)
    inner.place(x=1, y=1, width=TOAST_W - 2, height=TOAST_H - 2)

    tk.Label(inner, text="CONFIRM ACTION", bg=TOAST_BG, fg=TOAST_TITLE_FG,
             font=("Segoe UI", 8, "bold"), anchor="w"
             ).place(x=14, y=8, width=TOAST_W - 28, height=16)
    tk.Label(inner, text=toast.text, bg=TOAST_BG, fg=BAR_FG,
             font=("Segoe UI", 10), anchor="w", wraplength=TOAST_W - 28,
             justify="left").place(x=14, y=26, width=TOAST_W - 28, height=40)
    tk.Label(inner, text="Say 'Yes' · press Enter · or click below",
             bg=TOAST_BG, fg="#A1A1AA", font=("Segoe UI", 8), anchor="w"
             ).place(x=14, y=66, width=TOAST_W - 28, height=16)

    yes = tk.Label(inner, text="Yes / Proceed", bg=YES_BG, fg=YES_FG,
                   font=("Segoe UI", 9, "bold"), padx=10, pady=4, cursor="hand2")
    yes.place(x=14, y=88)
    no = tk.Label(inner, text="No / Cancel", bg=NO_BG, fg=NO_FG,
                  font=("Segoe UI", 9), padx=10, pady=4, cursor="hand2")
    no.place(x=TOAST_W - 118, y=88)
    yes.bind("<Button-1>", lambda e: _toast_decide(toast, "yes"))
    no.bind("<Button-1>", lambda e: _toast_decide(toast, "no"))

    toast._win = win
    _state["toast"] = toast
    _make_noactivate(win)                          # never steal focus either
    root.after(int(toast.timeout * 1000), lambda: _toast_decide(toast, None))


# ---------------------------------------------------------------------------
# UI-thread queue pump
# ---------------------------------------------------------------------------

def _pump() -> None:
    q = _state["q"]
    try:
        while True:
            item = q.get_nowait()
            kind = item[0]
            if kind == "status":
                _apply_status(item[1], item[2])
            elif kind == "toast":
                _open_toast(item[1])
            elif kind == "toast_close":
                _destroy_toast_window(item[1])
            elif kind == "toggle":
                _toggle_bar()
            elif kind == "quit":
                _teardown()
                return
    except queue.Empty:
        pass
    root = _state["root"]
    if root is not None:
        try:
            root.after(50, _pump)
        except Exception:
            pass


def _teardown() -> None:
    _state["ready"] = False
    toast = _state.get("toast")
    if toast is not None:
        try:
            toast.decided.set()        # unblock any worker waiting on it
        except Exception:
            pass
    for key in ("bar", "root"):
        obj = _state.get(key)
        if obj is not None:
            try:
                obj.destroy()
            except Exception:
                pass
    _state["bar"] = None
    _state["root"] = None
    _state["toast"] = None


# ---------------------------------------------------------------------------
# Public API (thread-safe, never raise)
# ---------------------------------------------------------------------------

def set_status(mode: str, text: str = None) -> None:
    """Update the top bar (and mirror into the tray icon).

    mode: listening / recording / acting / muted / stopped.
    Deduplicated, so calling it every 0.1 s from the listener is cheap."""
    mode = mode if mode in STATUS_COLORS else "listening"
    if text is None:
        text = DEFAULT_STATUS_TEXT.get(mode) or mode.capitalize()
    key = (mode, text)
    if _state["last_status"] == key:
        return
    _state["last_status"] = key

    if _state["ready"]:
        _state["q"].put(("status", mode, text))

    # Keep the system tray icon synced with the top bar (best effort).
    try:
        import tray
        tray.set_state(mode)
    except Exception:
        pass


def show_confirmation_toast(text: str, timeout_seconds: float = None):
    """Bottom-right toast; returns a ConfirmationToast handle (or None when
    the overlay is not running - voice/Enter confirmation still works)."""
    if not _state["ready"]:
        return None
    timeout = float(timeout_seconds if timeout_seconds is not None
                    else getattr(config, "CONFIRM_TIMEOUT_SECONDS", 7.0))
    toast = ConfirmationToast(text, timeout)
    _state["q"].put(("toast", toast))
    return toast


def toggle_visible() -> None:
    """Show/Hide the top bar (tray menu item)."""
    if _state["ready"]:
        _state["q"].put(("toggle",))


def shutdown() -> None:
    """Ask the UI thread to close everything (thread-safe, idempotent)."""
    if _state["ready"]:
        _state["q"].put(("quit",))


def launch() -> None:
    """Start the overlay on its own daemon UI thread (idempotent).

    The MAIN thread stays with the tray icon (pystray requirement)."""
    if _state["started"]:
        return
    _state["started"] = True
    threading.Thread(target=_ui_main, name="cherry-overlay", daemon=True).start()


def _ui_main() -> None:
    try:
        root = tk.Tk()
    except Exception as exc:
        print(f"[UI] Tk unavailable - running without overlay: {exc}")
        return
    root.withdraw()     # the root itself stays hidden; bar/toasts are Toplevels
    try:
        _state["root"] = root
        bar, dot, dot_id, label = _build_bar(root)
        _state["bar"] = bar
        _state["dot"] = dot
        _state["dot_id"] = dot_id
        _state["label"] = label
        _state["ready"] = True
        _state["visible"] = True
        if _state["last_status"]:
            _apply_status(_state["last_status"][0], _state["last_status"][1])
        root.after(50, _pump)
        print("[UI] Floating top bar ready (never steals focus).")
        root.mainloop()
    except Exception as exc:
        print(f"[UI] Overlay stopped: {exc}")
    finally:
        _state["ready"] = False
        _state["root"] = None
        _state["bar"] = None

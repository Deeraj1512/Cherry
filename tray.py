"""
Cherry - tray.py

Sprint 0 / Section 7.2: system-tray icon so Cherry runs with ZERO terminal.
The tray owns the main thread (pystray requirement on Windows) and is kept
in sync with overlay_ui.py: overlay_ui.set_status() recolors this icon, and
the menu can Show/Hide the floating Top Bar, Mute/Unmute the mic, open the
log and quit Cherry.

States (icon colour + tooltip):
  listening -> green |  recording -> cyan |  acting -> amber
  muted     -> grey  |  stopped -> dark grey

Graceful degradation: if pystray is not installed, PYSTRAY_AVAILABLE is False
and main.py falls back to console mode - Cherry still runs.
"""

import logging
import os
import threading

log = logging.getLogger("cherry.tray")

try:
    import pystray
    from PIL import Image, ImageDraw

    PYSTRAY_AVAILABLE = True
    _IMPORT_ERROR = ""
except Exception as _exc:  # pystray / Pillow missing -> console fallback
    PYSTRAY_AVAILABLE = False
    _IMPORT_ERROR = str(_exc)

STATE = {"mode": "listening"}
_ICON = {"icon": None}
_STOP_REQUESTED = {"value": False}


def request_stop() -> None:
    """Stop the tray icon from any thread (e.g. when Esc is pressed)."""
    _STOP_REQUESTED["value"] = True
    icon = _ICON.get("icon")
    if icon is not None:
        try:
            icon.stop()
        except Exception:
            pass


# Synced with overlay_ui.STATUS_COLORS (same palette as the top bar):
# green = listening, cyan = recording, amber = acting, grey = muted/stopped
COLORS = {
    "listening": (34, 197, 94),    # #22C55E
    "recording": (6, 182, 212),    # #06B6D4
    "acting": (245, 158, 11),      # #F59E0B
    "muted": (113, 113, 122),      # #71717A
    "stopped": (82, 82, 91),       # #52525B
}


def _icon_image(color):
    img = Image.new("RGB", (64, 64), color)
    d = ImageDraw.Draw(img)
    d.ellipse([16, 16, 48, 48], fill="white")
    return img


def set_state(mode: str) -> None:
    """Update the tray state (listening / recording / acting / muted / stopped)."""
    STATE["mode"] = mode if mode in COLORS else "listening"
    icon = _ICON.get("icon")
    if icon is None:
        return
    try:
        icon.icon = _icon_image(COLORS[STATE["mode"]])
        icon.title = f"Cherry: {STATE['mode']}"
        icon.update_menu()
    except Exception as exc:
        log.debug(f"Tray icon update failed: {exc}")


def _open_log():
    try:
        import bootstrap

        os.startfile(bootstrap.LOG_PATH)
    except Exception as exc:
        log.error(f"Could not open log: {exc}")


def _toggle_topbar(icon, item):
    """Show/Hide the OpenSky floating top bar (kept in overlay_ui.py)."""
    try:
        import overlay_ui

        overlay_ui.toggle_visible()
    except Exception as exc:
        log.error(f"Top bar toggle failed: {exc}")


def run_tray(on_quit, on_toggle_mute) -> None:
    """Run the tray icon on the MAIN thread until Quit is clicked."""
    if not PYSTRAY_AVAILABLE:
        raise RuntimeError(f"pystray not available: {_IMPORT_ERROR}")

    def _quit(icon, item):
        try:
            on_quit()
        finally:
            icon.stop()

    def _toggle(icon, item):
        try:
            on_toggle_mute()
        except Exception as exc:
            log.error(f"Mute toggle failed: {exc}")

    menu = pystray.Menu(
        pystray.MenuItem(lambda item: f"Cherry: {STATE['mode']}", None, enabled=False),
        pystray.MenuItem("Show/Hide Top Bar", _toggle_topbar),
        pystray.MenuItem(
            lambda item: "Unmute mic" if STATE["mode"] == "muted" else "Mute mic",
            _toggle,
        ),
        pystray.MenuItem("Open log", lambda icon, item: _open_log()),
        pystray.MenuItem("Quit", _quit),
    )
    icon = pystray.Icon(
        "cherry", _icon_image(COLORS["listening"]), "Cherry: listening", menu
    )
    _ICON["icon"] = icon
    log.info("Tray icon starting (listening).")
    icon.run()
    log.info("Tray icon stopped.")

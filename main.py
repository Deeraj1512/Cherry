"""
Cherry - main.py

Entry point - Sprint 0 zero-terminal architecture:

  import bootstrap; bootstrap.setup()   <- FIRST (P-10/M-2), then everything
  single-instance mutex (Section 7.3)   <- never double-start the mic
  wake-listener thread  -> queue        <- P-04 listener, P-02 exit sentinel
  agent-worker thread   <- queue        <- lazy brain import (M-3)
  tray icon on the MAIN thread          <- Section 7.2 (console fallback if
                                            pystray is not installed)

Run hidden at logon with Start_Cherry.vbs (pythonw.exe). Logs to cherry.log.

Latest round:
- BUG FIX (cherry.log): Ollama is pinged and auto-started silently before
  the models load, so a fresh reboot can no longer produce "Failed to
  connect to Ollama".
- The OpenSky floating top bar (overlay_ui.py) runs on its own UI thread:
  live status, mic (Talk Now) and Stop buttons, plus bottom-right
  confirmation toasts - all without ever stealing keyboard/mouse focus.
"""

import bootstrap

bootstrap.setup()  # MUST run before any other Cherry import (P-10/M-2)

import ctypes
import logging
import os
import queue
import subprocess
import threading
import time
import urllib.request

import overlay_ui

log = logging.getLogger("cherry.main")

_MUTEX_NAME = "Global\\Cherry_SingleInstance_Mutex"
_MUTEX_HANDLE = {"value": None}


def _acquire_single_instance_mutex() -> bool:
    """Section 7.3: named mutex so reboot + manual launch never double-start
    the microphone. ERROR_ALREADY_EXISTS (183) -> another Cherry is running."""
    if os.name != "nt":
        return True
    try:
        handle = ctypes.windll.kernel32.CreateMutexW(None, False, _MUTEX_NAME)
        if ctypes.windll.kernel32.GetLastError() == 183:
            return False
        _MUTEX_HANDLE["value"] = handle
        return True
    except Exception as exc:
        log.warning("Mutex check skipped (%s) - continuing.", exc)
        return True


def _ensure_ollama() -> None:
    """BUG FIX (cherry.log): after a reboot Ollama is often not running yet,
    which made Cherry fail with 'Failed to connect to Ollama'. Ping the local
    /api/tags endpoint and, when there is no answer, start `ollama serve`
    silently (CREATE_NO_WINDOW - never pops a console) and wait up to
    OLLAMA_STARTUP_WAIT_SECONDS before continuing."""
    import config

    def _running() -> bool:
        try:
            with urllib.request.urlopen(config.OLLAMA_TAGS_URL, timeout=1.0) as resp:
                return getattr(resp, "status", 200) == 200
        except Exception:
            return False

    if _running():
        log.info("Ollama is already running.")
        return

    log.info("Ollama not running - starting 'ollama serve' silently...")
    try:
        popen_kwargs = {}
        if os.name == "nt":
            popen_kwargs["creationflags"] = 0x08000000   # CREATE_NO_WINDOW
        subprocess.Popen(
            ["ollama", "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **popen_kwargs,
        )
    except FileNotFoundError:
        log.warning("'ollama' not found on PATH - cannot auto-start.")
        return
    except Exception as exc:
        log.warning("Could not auto-start Ollama: %s", exc)
        return

    wait = float(getattr(config, "OLLAMA_STARTUP_WAIT_SECONDS", 5.0))
    deadline = time.time() + wait
    while time.time() < deadline:
        if _running():
            log.info("Ollama is up after %.1f s.", wait - (deadline - time.time()))
            return
        time.sleep(0.5)
    log.warning("Ollama did not answer within %.0f s - continuing anyway.", wait)


def _is_stop_command(command: str) -> bool:
    low = (command or "").lower().strip()
    if not low:
        return False
    import config

    if low in config.STOP_WORDS:
        return True
    words = low.split()
    return "stop" in words or "cancel" in words or "abort" in words


def _console_fallback(quit_event: threading.Event) -> None:
    """Blocking loop used when the tray stack is unavailable."""
    print("Cherry console mode: say 'Hey Cherry', hold Ctrl+Space to talk, "
          "press Esc to quit. (Install pystray for the tray icon.)")
    log.info("Running in console mode (pystray unavailable).")
    while not quit_event.is_set():
        time.sleep(0.5)


def main() -> None:
    if not _acquire_single_instance_mutex():
        log.info("Cherry is already running - exiting silently.")
        os._exit(0)

    import config
    import safety
    import voice

    quit_event = threading.Event()
    command_queue = queue.Queue()

    log.info("=" * 62)
    log.info("  %s - personal desktop voice agent (Windows 11)", config.AGENT_NAME)
    log.info("=" * 62)
    log.info("Hands-free: say 'Hey Cherry <command>' or just 'Hey Cherry'.")
    log.info("Manual: hold Ctrl+Space, or click the top-bar mic (Talk Now).")
    log.info("Top bar: live status + Stop button - it never steals focus.")

    # Floating top bar on its own UI thread (tray keeps the MAIN thread).
    overlay_ui.launch()
    overlay_ui.set_status("acting", "Loading models...")

    # BUG FIX: never fail with 'Failed to connect to Ollama' after a reboot.
    _ensure_ollama()

    log.info("Loading Whisper (CPU int8) - this can take a few seconds...")
    wake_model, command_model = voice.load_models()
    log.info("Whisper ready. Starting wake listener + agent worker threads.")

    def _on_quit():
        quit_event.set()
        voice.QUIT_EVENT.set()
        safety.STOP_EVENT.set()
        overlay_ui.shutdown()
        # Esc / wake-thread exit must also close the tray icon (M-1).
        try:
            tray.request_stop()
        except Exception:
            pass

    def _on_toggle_mute():
        if voice.MUTED.is_set():
            voice.MUTED.clear()
            mode = "acting" if voice.ACTING.is_set() else "listening"
            overlay_ui.set_status(mode)
            tray.set_state(mode)
            voice.speak("Microphone on.")
        else:
            voice.MUTED.set()
            overlay_ui.set_status("muted")
            tray.set_state("muted")
            voice.speak("Microphone muted.")

    def _wake_loop():
        """P-04 listener thread: wake word or Ctrl+Space -> command queue."""
        while not quit_event.is_set():
            try:
                command = voice.listen_for_wake_word_and_command(
                    wake_model, command_model)
            except Exception as exc:
                log.error("Wake listener error: %s", exc)
                time.sleep(0.5)
                continue
            if command == voice.EXIT_SENTINEL:      # P-02 (M-1): Esc really quits
                log.info("Exit requested (Esc) - shutting down.")
                _on_quit()
                break
            command = (command or "").strip()
            if not command:
                continue
            low = command.lower()
            if voice.ACTING.is_set():
                # Mid-task commands are only honoured for "stop" (P-08/B-4).
                if _is_stop_command(command):
                    log.info("[STOP] Mid-task stop requested.")
                    safety.STOP_EVENT.set()
                    voice.speak("Stopping.")
                else:
                    log.info("Ignored command while acting: %.60s", command)
                continue
            if _is_stop_command(command) and low in config.STOP_WORDS:
                log.info("Nothing to stop - ignoring.")
                continue
            log.info("[YOU] %s", command)
            command_queue.put(command)

    def _worker_loop():
        """Agent worker: one turn at a time, lazy brain import (M-3)."""
        while not quit_event.is_set():
            try:
                command = command_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                import brain
            except Exception as exc:
                log.error("Could not load the agent brain: %s", exc)
                voice.speak("Sorry, my brain failed to load.")
                continue
            voice.ACTING.set()
            try:
                overlay_ui.set_status("acting", "Working on it...")
                tray.set_state("acting")
            except Exception:
                pass
            try:
                reply = brain.run_agent_turn(command, command_model)
            except Exception as exc:
                log.error("Agent turn failed: %s", exc)
                reply = "Sorry, something went wrong."
            finally:
                voice.ACTING.clear()
                try:
                    overlay_ui.set_status("listening")
                    tray.set_state("listening")
                except Exception:
                    pass
            voice.speak(reply or "Done.")

    # Module-level reference for the mute callback (set before tray start).
    global tray
    try:
        import tray
    except Exception as exc:
        log.error("Tray module import failed: %s", exc)
        tray = None

    threading.Thread(target=_wake_loop, name="wake-listener", daemon=True).start()
    threading.Thread(target=_worker_loop, name="agent-worker", daemon=True).start()

    voice.speak(f"Hi, I am {config.AGENT_NAME}. Say hey cherry whenever you need me.")

    # The tray owns the MAIN thread (Section 7.2); console mode otherwise.
    if tray is not None and getattr(tray, "PYSTRAY_AVAILABLE", False):
        try:
            tray.run_tray(on_quit=_on_quit, on_toggle_mute=_on_toggle_mute)
        except Exception as exc:
            log.error("Tray crashed (%s) - switching to console mode.", exc)
            _console_fallback(quit_event)
    else:
        if tray is not None:
            log.info("Tray unavailable: %s", getattr(tray, "_IMPORT_ERROR", ""))
        _console_fallback(quit_event)

    # ---- Shutdown (Section 7.2 Quit requirements) ----
    log.info("Shutting down Cherry...")
    _on_quit()
    safety.STOP_EVENT.set()
    voice.QUIT_EVENT.set()
    try:
        voice.speak("Goodbye!")
    except Exception:
        pass
    voice.MUTED.set()  # silence any teardown TTS after the goodbye
    # Give the threads a moment to notice, then hard-exit (pythonw-safe).
    deadline = time.time() + 2.0
    for thread in threading.enumerate():
        if thread.name in ("wake-listener", "agent-worker"):
            remaining = max(0.0, deadline - time.time())
            thread.join(timeout=remaining)
    log.info("%s shutdown complete.", config.AGENT_NAME)
    os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log.info("Interrupted - goodbye.")
        os._exit(0)

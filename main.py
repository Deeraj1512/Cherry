import bootstrap
logger = bootstrap.setup()

import sys
import os
import threading
import queue
import subprocess
import pystray
from PIL import Image, ImageDraw

# Ensure D:\Cherry is in path for direct top-level imports
sys.path.insert(0, r"D:\Cherry")

import config
import overlay_ui
import voice
import fast_router
import actions

# Single-instance mutex
import win32event
import win32api
mutex = win32event.CreateMutex(None, False, "CherryAgentMutex")
if win32api.GetLastError() == 183:
    sys.exit(0)

# Auto-start Ollama
try:
    subprocess.Popen(["ollama", "serve"], creationflags=subprocess.CREATE_NO_WINDOW)
except Exception:
    pass

command_queue = queue.Queue()
ui = None
voice_engine = None

def worker_thread():
    global ui, voice_engine
    while True:
        cmd = command_queue.get()
        if cmd.lower() in ["stop", "exit", "quit cherry"]:
            ui.root.quit()
            break
            
        if not fast_router.try_fast_path(cmd, ui, voice_engine):
            fast_router.ask_ollama_fallback(cmd, ui, voice_engine)
        command_queue.task_done()

def create_tray_icon():
    image = Image.new('RGB', (64, 64), color=(59, 130, 246))
    draw = ImageDraw.Draw(image)
    draw.text((10, 15), "C", fill="white", font_size=40)
    
    def on_show_hide(tray_icon, item):
        if ui.root.winfo_viewable():
            ui.root.withdraw()
        else:
            ui.root.deiconify()
            
    def on_quit(tray_icon, item):
        ui.root.quit()
        tray_icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("Show/Hide Top Bar", on_show_hide),
        pystray.MenuItem("Open Log", lambda: os.startfile(r"D:\Cherry\cherry.log")),
        pystray.MenuItem("Quit Cherry", on_quit)
    )
    return pystray.Icon("Cherry", image, "Cherry Agent", menu)

def main():
    global ui, voice_engine
    ui = overlay_ui.OverlayUI(command_queue, voice_trigger_wrapper, voice_stop_wrapper)
    voice_engine = voice.VoiceEngine(command_queue)
    
    threading.Thread(target=worker_thread, daemon=True).start()
    
    tray = create_tray_icon()
    threading.Thread(target=tray.run, daemon=True).start()
    
    ui.build_and_run()

def voice_trigger_wrapper():
    voice_engine.trigger_wake()

def voice_stop_wrapper():
    voice_engine.stop_listening()

if __name__ == "__main__":
    main()
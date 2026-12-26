import re
import os
import time
import difflib
import pyautogui
import pygetwindow as gw
import subprocess
import config
from pywinauto import Application
from pywinauto.desktop import Desktop

def is_financial_blocked(text):
    pattern = r'\b(?:' + '|'.join(config.FINANCIAL_KEYWORDS) + r')\b'
    return bool(re.search(pattern, text, re.IGNORECASE))

def request_confirmation(action_desc, ui, voice_engine):
    import threading
    decision_event = threading.Event()
    result_holder = {'result': False}
    
    ui.show_confirmation_toast(f"Confirm: {action_desc}?", decision_event, result_holder)
    voice_engine.speak("Should I proceed? Say yes or press Enter.")
    
    # Simple voice listen for yes/proceed/allow during timeout
    # (In a full implementation, this would hook into voice_engine's live buffer)
    decision_event.wait(timeout=config.CONFIRM_TIMEOUT_SECONDS)
    ui._destroy_toast()
    return result_holder['result']

def open_app(app_name):
    app_map = {
        "whatsapp": "whatsapp", "calculator": "calc", "notepad": "notepad",
        "chrome": "chrome", "brave": "brave", "edge": "msedge", 
        "comet": "comet", "file explorer": "explorer"
    }
    target = app_map.get(app_name.lower(), app_name)
    subprocess.Popen(f"start {target}", shell=True)
    time.sleep(1)
    try:
        wins = gw.getWindowsWithTitle(target)
        for w in wins:
            if "cherry" not in w.title.lower():
                w.activate()
                break
    except Exception:
        pass

def open_folder(folder_name):
    paths = {
        "downloads": os.path.expanduser("~/Downloads"),
        "documents": os.path.expanduser("~/Documents"),
        "pictures": os.path.expanduser("~/Pictures"),
        "desktop": os.path.expanduser("~/Desktop")
    }
    target = paths.get(folder_name.lower(), folder_name)
    os.startfile(target)

def open_latest_file(folder_name, ext_filter):
    folder_path = {
        "downloads": os.path.expanduser("~/Downloads"),
        "documents": os.path.expanduser("~/Documents")
    }.get(folder_name.lower(), folder_name)
    
    files = [f for f in os.listdir(folder_path) if f.lower().endswith(ext_filter.lower())]
    if files:
        latest = max(files, key=lambda f: os.path.getmtime(os.path.join(folder_path, f)))
        os.startfile(os.path.join(folder_path, latest))

def play_youtube(query, fullscreen=False, result_index=1):
    import urllib.parse
    encoded = urllib.parse.quote(query)
    url = f"https://www.youtube.com/results?search_query={encoded}&sp=EgIQAQ%253D%253D"
    subprocess.Popen(f"start chrome {url}", shell=True)
    time.sleep(3)
    # Simplified spatial click: tab to result, enter
    pyautogui.press('tab', presses=4)
    pyautogui.press('enter')
    time.sleep(2)
    if fullscreen:
        pyautogui.press('f')

def close_browser_tabs(count=1, target_site=""):
    pyautogui.PAUSE = 0
    wins = gw.getAllWindows()
    for w in wins:
        if any(browser in w.title.lower() for browser in ["chrome", "brave", "edge", "comet", "firefox", "youtube"]):
            if "cherry" not in w.title.lower():
                w.activate()
                time.sleep(0.2)
                for _ in range(min(max(1, int(count)), 5)):
                    pyautogui.hotkey('ctrl', 'w')
                break
    pyautogui.PAUSE = 0.1

def set_volume(level):
    pyautogui.PAUSE = 0
    for _ in range(50):
        pyautogui.press('volumedown')
    for _ in range(level // 2):
        pyautogui.press('volumeup')
    pyautogui.PAUSE = 0.1

def get_spatial_elements():
    desktop = Desktop(backend="uia")
    try:
        focused_win = desktop.window(handle=gw.getActiveWindow().hwnd)
        elements = focused_win.descendants(control_type="Button") + focused_win.descendants(control_type="ListItem")
        rects = [(elem.element_info.name, elem.rectangle()) for elem in elements if elem.element_info.name]
        # Sort top-to-bottom, left-to-right
        rects.sort(key=lambda x: (x[1].top, x[1].left))
        return rects
    except Exception:
        return []

def click_target(target, ui, voice_engine):
    if is_financial_blocked(target):
        if not request_confirmation(f"Click financial-related target: {target}", ui, voice_engine):
            return
            
    elements = get_spatial_elements()
    # Simplified fuzzy match
    names = [e[0].lower() for e in elements]
    matches = difflib.get_close_matches(target.lower(), names, n=1, cutoff=0.6)
    if matches:
        for name, rect in elements:
            if matches[0] in name.lower():
                pyautogui.click(rect.mid_point())
                return

def type_text_smart(text, press_enter=False, ui, voice_engine):
    active_title = gw.getActiveWindow().title.lower() if gw.getActiveWindow() else ""
    risky_apps = ["whatsapp", "telegram", "discord", "gmail", "outlook", "sign in", "log in"]
    
    if press_enter and any(app in active_title for app in risky_apps):
        if not request_confirmation(f"Type and send: {text}", ui, voice_engine):
            return
            
    pyautogui.write(text, interval=0.05)
    if press_enter:
        pyautogui.press('enter')
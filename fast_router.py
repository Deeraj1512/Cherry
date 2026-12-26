import re
import json
import config
import actions
import ollama

def try_fast_path(command, ui, voice_engine):
    cmd = command.lower()
    
    # Volume
    vol_match = re.search(r'(?:set|change) volume (?:to )?(\d+)', cmd)
    if vol_match:
        actions.set_volume(int(vol_match.group(1)))
        return True
        
    if "mute" in cmd:
        import pyautogui
        pyautogui.press('volumemute')
        return True
        
    # Close tabs
    close_match = re.search(r'close (\d+) (.*) tabs?', cmd)
    if close_match:
        actions.close_browser_tabs(int(close_match.group(1)), close_match.group(2))
        return True
        
    # Open app/site
    for site, url in config.COMMON_SITES.items():
        if f"open {site}" in cmd or f"go to {site}" in cmd:
            import subprocess
            subprocess.Popen(f"start {url}", shell=True)
            return True
            
    for app in ["whatsapp", "calculator", "notepad", "chrome", "brave", "edge", "comet"]:
        if f"open {app}" in cmd:
            actions.open_app(app)
            return True
            
    # Open folder
    folder_match = re.search(r'open (?:folder )?(downloads|documents|pictures|desktop)', cmd)
    if folder_match:
        actions.open_folder(folder_match.group(1))
        return True
        
    # Open latest file
    latest_match = re.search(r'open latest (.*) in (downloads|documents)', cmd)
    if latest_match:
        actions.open_latest_file(latest_match.group(2), latest_match.group(1))
        return True

    # Play youtube
    yt_match = re.search(r'play (.*) on youtube(?: in full screen)?', cmd)
    if yt_match:
        actions.play_youtube(yt_match.group(1), fullscreen=("full screen" in cmd))
        return True

    # Spatial click
    click_match = re.search(r'click (?:row|col)?\s*(\d+)', cmd)
    if click_match:
        actions.click_target(f"row {click_match.group(1)}", ui, voice_engine)
        return True

    return False

def ask_ollama_fallback(command, ui, voice_engine):
    ui.set_status("Thinking...", config.UI_AMBER)
    active_title = "Unknown"
    try:
        import pygetwindow as gw
        active_title = gw.getActiveWindow().title
    except Exception:
        pass
        
    elements = actions.get_spatial_elements()[:30]
    elem_str = "\n".join([f"[Row {i}, Col 1] {e[0]}" for i, e in enumerate(elements)])
    
    prompt = f"""Active Window: {active_title}
Screen Elements:
{elem_str}
User Command: {command}
Return ONLY valid JSON: {{"action": "click"|"type"|"search"|"reply", "target": "...", "reply": "..."}}"""

    try:
        # Using the pre-installed 'ollama' python package instead of requests
        response = ollama.chat(
            model=config.OLLAMA_MODEL,
            messages=[{'role': 'user', 'content': prompt}],
            format='json',
            options={
                "temperature": 0.1,
                "num_ctx": 4096,
                "num_predict": 140
            }
        )
        
        # Parse the JSON string returned by the model
        result = json.loads(response['message']['content'])
        
        if result.get("action") == "reply" and result.get("reply"):
            voice_engine.speak(result["reply"])
        elif result.get("action") == "click" and result.get("target"):
            actions.click_target(result["target"], ui, voice_engine)
        elif result.get("action") == "type" and result.get("target"):
            actions.type_text_smart(result["target"], press_enter=True, ui=ui, voice_engine=voice_engine)
            
    except Exception as e:
        voice_engine.speak("I couldn't process that command.")
        print(f"Ollama fallback error: {e}")
        
    ui.set_status("Ready", config.UI_GREEN)
"""
Cherry - tools package

Ollama native function-calling schemas (TOOLS) plus the execute_tool
dispatcher that routes a chosen tool call to its implementation.

Audit alignment:
- T-1/P-09: play_youtube schema now exposes result_index (1-based), so
  "play the second song" is reachable through function calling.
- T-2/Section 4: universal agentic tools added (open_folder, list_files,
  open_path, scroll, press_key, hotkey, wait_for_window, screenshot_ocr,
  stop_task, minimize_window, close_window).
- T-3: relative imports (`from . import ...`) so package import order can
  never break again.
"""

from . import app_tools, browser_tools, system_tools, ocr_tools

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": (
                "Open any safe, normal Windows application (WhatsApp, Brave, Chrome, "
                "Edge, Notepad, Calculator, Spotify, VS Code, VLC, Telegram, Word, etc.). "
                "Payment/credential/system-utility targets are refused."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "app_name": {
                        "type": "string",
                        "description": "App name, e.g. 'whatsapp', 'brave', 'spotify', 'calculator'.",
                    },
                    "fallback_command": {
                        "type": "string",
                        "description": "Optional original spoken command, used only when app_name is empty.",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_folder",
            "description": "Open a folder by name or alias (downloads, documents, pictures, desktop, music, videos) or a real path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "folder": {"type": "string", "description": "Folder alias or path, e.g. 'downloads'."},
                },
                "required": ["folder"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files in a folder newest-first WITH size and modified time. Use before opening 'the latest' file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "folder": {"type": "string", "description": "Folder alias or path."},
                    "pattern": {"type": "string", "description": "Optional filename filter, e.g. 'pdf' or '*.pdf'."},
                },
                "required": ["folder"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_path",
            "description": "Open a file with its default app (asks first when the request sounds destructive).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Full file path."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "click_element",
            "description": "Click a visible UI element by its exact label or its 1-based number from the screen snapshot.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Exact element label or 1-based number."},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Type text into the focused input box. Set press_enter=True to submit/send (Cherry asks for spoken confirmation first).",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to type."},
                    "press_enter": {"type": "boolean", "description": "Press Enter after typing (send/submit)."},
                    "expected_in_window": {"type": "string", "description": "Part of the window title to focus first, e.g. 'WhatsApp'."},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_screen_elements",
            "description": "List the numbered clickable/typable elements of the active window. Use it before clicking when unsure.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "screenshot_ocr",
            "description": "Read pixel text the element list cannot see (canvas, download bubbles, overlays). Returns the merged numbered snapshot.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scroll",
            "description": "Scroll the focused window up or down.",
            "parameters": {
                "type": "object",
                "properties": {
                    "direction": {"type": "string", "enum": ["up", "down"]},
                    "amount": {"type": "integer", "description": "Wheel notches (default 5)."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "press_key",
            "description": "Press a single keyboard key, e.g. 'esc', 'enter', 'f'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                },
                "required": ["key"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "hotkey",
            "description": "Press a key combination, e.g. ['ctrl','c'] or 'ctrl+s'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "keys": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Keys to combine, e.g. ['ctrl', 'c'].",
                    },
                },
                "required": ["keys"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait_for_window",
            "description": "Wait for a window whose title contains the given text, focus it and verify the focus.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "timeout": {"type": "integer", "description": "Max seconds (default 6)."},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "minimize_window",
            "description": "Minimize a window by part of its title.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_window",
            "description": "Close a window by part of its title (asks first when unsaved work is likely).",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "stop_task",
            "description": "Stop the current task immediately.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_website",
            "description": "Open a website by URL or a common site name (google, youtube, gmail, maps, github, chatgpt).",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL or site name."},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_google",
            "description": "Search Google for a query and open the results page.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "play_youtube",
            "description": "Search YouTube and play a chosen video result (1 = first, 2 = second, ...).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Song or video to play."},
                    "fullscreen": {"type": "boolean", "description": "Switch to fullscreen after playing."},
                    "result_index": {"type": "integer", "description": "1-based result number; 2 = second search result."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "select_result",
            "description": "Open the 1-based search-result link on the current YouTube/Google results tab.",
            "parameters": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer", "description": "1-based result number."},
                },
                "required": ["index"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_browser_tabs",
            "description": "Close tabs in a browser window (never in Cherry's own terminal).",
            "parameters": {
                "type": "object",
                "properties": {
                    "count": {"type": "integer", "description": "How many tabs to close (1-5)."},
                    "target_site": {"type": "string", "description": "Optional site keyword like 'youtube' or 'brave'."},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "media_control",
            "description": "Media/volume control: playpause, nexttrack, prevtrack, volumeup, volumedown, volumemute, or setvolume with level 0-100.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["playpause", "nexttrack", "prevtrack",
                                 "volumeup", "volumedown", "volumemute", "setvolume"],
                    },
                    "level": {"type": "integer", "description": "Volume percent for setvolume (0-100)."},
                },
                "required": ["action"],
            },
        },
    },
]


def _as_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1")
    return default


def execute_tool(tool_name: str, tool_args: dict, whisper_model=None) -> str:
    """Route one tool call to its implementation; never raises."""
    tool_args = tool_args or {}
    try:
        if tool_name == "open_app":
            return app_tools.open_app(
                str(tool_args.get("app_name", "") or ""),
                str(tool_args.get("fallback_command", "") or ""),
            )
        if tool_name == "open_folder":
            return app_tools.open_folder(
                str(tool_args.get("folder", "") or ""), whisper_model)
        if tool_name == "list_files":
            return app_tools.list_files(
                str(tool_args.get("folder", "downloads") or "downloads"),
                str(tool_args.get("pattern", "") or ""),
            )
        if tool_name == "open_path":
            return app_tools.open_path(
                str(tool_args.get("path", "") or ""), whisper_model)
        if tool_name == "click_element":
            return app_tools.click_element(
                str(tool_args.get("target", "") or ""), whisper_model)
        if tool_name == "type_text":
            return app_tools.type_text(
                str(tool_args.get("text", "") or ""),
                _as_bool(tool_args.get("press_enter", False)),
                str(tool_args.get("expected_in_window", "") or ""),
                whisper_model,
            )
        if tool_name == "get_screen_elements":
            return app_tools.get_screen_elements()
        if tool_name == "screenshot_ocr":
            return ocr_tools.screenshot_ocr()
        if tool_name == "scroll":
            return system_tools.scroll(
                str(tool_args.get("direction", "down") or "down"),
                _as_int(tool_args.get("amount", 5), 5),
            )
        if tool_name == "press_key":
            return system_tools.press_key(str(tool_args.get("key", "") or ""))
        if tool_name == "hotkey":
            return system_tools.hotkey(tool_args.get("keys", ""))
        if tool_name == "wait_for_window":
            return app_tools.wait_for_window(
                str(tool_args.get("title", "") or ""),
                _as_int(tool_args.get("timeout", 6), 6),
            )
        if tool_name == "minimize_window":
            return app_tools.minimize_window(str(tool_args.get("title", "") or ""))
        if tool_name == "close_window":
            return app_tools.close_window(
                str(tool_args.get("title", "") or ""), whisper_model)
        if tool_name == "stop_task":
            return system_tools.stop_task()
        if tool_name == "open_website":
            return browser_tools.open_website(str(tool_args.get("url", "") or ""))
        if tool_name == "search_google":
            return browser_tools.search_google(str(tool_args.get("query", "") or ""))
        if tool_name == "play_youtube":
            return browser_tools.play_youtube(
                str(tool_args.get("query", "") or ""),
                _as_bool(tool_args.get("fullscreen", False)),
                _as_int(tool_args.get("result_index", 1), 1),
            )
        if tool_name == "select_result":
            return browser_tools.select_result(_as_int(tool_args.get("index", 1), 1))
        if tool_name == "close_browser_tabs":
            return browser_tools.close_browser_tabs(
                _as_int(tool_args.get("count", 1), 1),
                str(tool_args.get("target_site", "") or ""),
            )
        if tool_name == "media_control":
            level = tool_args.get("level")
            return system_tools.media_control(
                str(tool_args.get("action", "") or ""),
                _as_int(level, None) if level is not None else None,
            )
        return f"Unknown tool: {tool_name}"
    except Exception as exc:
        return f"{tool_name} failed: {exc}"

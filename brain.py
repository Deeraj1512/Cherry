# Cherry - brain.py
# Ollama (qwen2.5:3b) agent loop: Observe -> Act (exactly ONE tool call per step) -> Verify.

import ast
import json
import logging
import re
import time
from collections import deque

import ollama

import config
import overlay_ui
import safety
from tools import TOOLS, execute_tool
from tools import app_tools

log = logging.getLogger("cherry.brain")

STOP_EVENT = safety.STOP_EVENT

SYSTEM_PROMPT = f"""You are {config.AGENT_NAME}, a Windows 11 desktop agent. You control the computer by calling ONE tool per reply. You receive a numbered screen snapshot after every tool result.

OUTPUT FORMAT (mandatory):
- Think silently. Output ONLY a tool call, or ONE short final sentence.
- Never write a tool call as plain text in a sentence - the user cannot see or use that.
- Never output two tool calls. Never invent element numbers.
- If the snapshot lacks what you need, call get_screen_elements or screenshot_ocr.
- If the app is not ready, repeat the same logical action once; after a second identical failure, tell the user briefly what is blocking you.
- After any tool whose result says "confirm" or "blocked", stop and report.
- Compound requests: do the FIRST action now, then continue with the next one on the following step.

HARD RULES
- Sending, saving, downloading, installing, deleting: the tool layer asks the user for you (voice confirmation). Never re-ask, never retry these after a "no".
- Payment/checkout/bank/UPI surfaces are blocked. Do not attempt workarounds.
- Task complete => reply exactly ONE short sentence (e.g. "Done.", "Message sent.", "Playing song on YouTube."). No paths, no URLs.

WHATSAPP: WhatsApp Desktop is ALREADY logged in - NEVER invent phone numbers and NEVER try to log in. Whisper often mishears Indian names: always treat the name as a CONTACT NAME and pick the closest real contact in the snapshot. Message flow, one step each: open_app("whatsapp") -> click_element("Search or start a new chat") -> type_text("<contact>", expected_in_window="WhatsApp") -> click_element("<contact>") -> type_text("<message>", press_enter=True, expected_in_window="WhatsApp"). NEVER call click_element("Send"); sending happens through press_enter.
CALCULATOR: open_app("calculator"), then type_text("156*148", press_enter=True, expected_in_window="Calculator"). Use * for times, + plus, - minus, / divided by.
FOLDERS/FILES: open_folder("downloads"), list_files("downloads", pattern="pdf"), then open_path("<full path>") - the file list shows modified times, so "latest" means the first entry.

STEP BUDGET: you have {config.MAX_AGENT_STEPS} steps. Prefer the shortest path.
"""

try:
    _OLLAMA = ollama.Client(timeout=config.OLLAMA_TIMEOUT_SECONDS)
except TypeError:
    _OLLAMA = None

_OLLAMA_OPTIONS = {
    "temperature": config.OLLAMA_TEMPERATURE,
    "num_ctx": config.OLLAMA_NUM_CTX,
    "num_predict": config.OLLAMA_NUM_PREDICT,
    "repeat_penalty": config.OLLAMA_REPEAT_PENALTY,
    "top_k": config.OLLAMA_TOP_K,
}

_RECENT_TURNS = deque(maxlen=3)

def _chat(messages, use_tools=True):
    kwargs = {
        "model": config.OLLAMA_MODEL_NAME,
        "messages": messages,
        "options": dict(_OLLAMA_OPTIONS),
    }
    if use_tools:
        kwargs["tools"] = TOOLS
    if _OLLAMA is not None:
        try:
            return _OLLAMA.chat(**kwargs)
        except TypeError:
            kwargs.pop("tools", None)
            return _OLLAMA.chat(**kwargs)
    try:
        return ollama.chat(**kwargs)
    except TypeError:
        kwargs.pop("tools", None)
        return ollama.chat(**kwargs)

def _flatten_tool_messages(messages):
    flat = []
    for msg in messages:
        role = msg.get("role")
        if role == "tool":
            flat.append({"role": "user",
                         "content": "Tool result: " + str(msg.get("content", ""))})
        elif role == "assistant" and msg.get("tool_calls"):
            flat.append({"role": "assistant",
                         "content": msg.get("content") or "(tool call)"})
        else:
            flat.append(msg)
    return flat

def _field(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)

def _parse_tool_call(call):
    fn = _field(call, "function", None) or {}
    name = _field(fn, "name", "") or ""
    raw_args = _field(fn, "arguments", None)
    args = {}
    if isinstance(raw_args, dict):
        args = dict(raw_args)
    elif isinstance(raw_args, str):
        try:
            parsed = json.loads(raw_args)
            if isinstance(parsed, dict):
                args = parsed
        except json.JSONDecodeError:
            args = {}
    return str(name).strip(), args

# ---------------------------------------------------------------------------
# Text-to-tool-call fallback parser
# ---------------------------------------------------------------------------
def _tool_param_meta():
    order, required = {}, {}
    for tool in TOOLS:
        fn = tool.get("function", {}) or {}
        tool_name = str(fn.get("name", ""))
        params = (fn.get("parameters", {}) or {}).get("properties", {}) or {}
        req = (fn.get("parameters", {}) or {}).get("required", []) or []
        order[tool_name] = ([p for p in req if p in params]
                            + [p for p in params if p not in req])
        required[tool_name] = [p for p in req if p in params]
    return order, required

_TOOL_PARAM_ORDER, _TOOL_REQUIRED = _tool_param_meta()
_KNOWN_TOOLS = frozenset(_TOOL_PARAM_ORDER)

_TEXT_CALL_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)\s*[.;]?\s*$", re.DOTALL)
_CALL_ANYWHERE_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*\(((?:[^()]|\([^()]*\))*)\)")
_FENCE_RE = re.compile(r"```")
_PREFIX_RE = re.compile(
    r"^\s*(?:```[a-zA-Z]*\s*|(?:assistant|cherry|tool[_ ]?call|action)\s*[:\-]\s*)+",
    re.IGNORECASE)

_REPLY_TOOL_HINT_RE = re.compile(
    r"(tool_call|function_call|openwebsite|open_app\s*\(|click_element\s*\(|"
    r"type_text\s*\(|play_youtube\s*\(|open_website\s*\(|search_google\s*\(|"
    r"get_screen_elements\s*\(|media_control\s*\(|select_result\s*\(|"
    r"close_browser_tabs\s*\(|open_folder\s*\(|list_files\s*\(|open_path\s*\(|"
    r"screenshot_ocr\s*\(|scroll\s*\(|press_key\s*\(|hotkey\s*\(|"
    r"wait_for_window\s*\(|minimize_window\s*\(|close_window\s*\(|"
    r"stop_task\s*\()", re.IGNORECASE)

def _split_top_level(text: str) -> list:
    parts, buf, depth, quote = [], [], 0, ""
    for ch in text:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
            buf.append(ch)
            continue
        if ch in "([{":
            depth += 1
            buf.append(ch)
            continue
        if ch in ")]}":
            depth = max(0, depth - 1)
            buf.append(ch)
            continue
        if ch == "," and depth <= 0:
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    tail = "".join(buf)
    if tail.strip() or parts:
        parts.append(tail)
    return parts

def _literal(token: str):
    token = (token or "").strip()
    if not token:
        return ""
    try:
        return ast.literal_eval(token)
    except Exception:
        return token.strip("`\"' ")

def _parse_text_tool_call(content: str):
    """Parse plain-text tool calls like open_website("youtube"),
    play_youtube("kesariya"), click_element("Search"),
    type_text("156*148", press_enter=True, expected_in_window="Calculator"),
    or even bare tool names like "get_screen_elements".

    Returns (name, args) when the text really is a tool call, else None."""
    text = (content or "").strip()
    if not text:
        return None

    text = _FENCE_RE.sub("", text).strip()
    text = _PREFIX_RE.sub("", text).strip()

    # 1. Check for tool_name(...) pattern
    match = _TEXT_CALL_RE.match(text)
    if not match:
        match = _CALL_ANYWHERE_RE.search(text)
    
    if match:
        name = match.group(1).strip().lower()
        if name in _KNOWN_TOOLS:
            params = _TOOL_PARAM_ORDER[name]
            raw = (match.group(2) or "").strip()
            args = {}
            if raw:
                pos_index = 0
                for piece in _split_top_level(raw):
                    piece = piece.strip()
                    if not piece:
                        continue
                    kw = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$", piece, re.DOTALL)
                    if kw and kw.group(1) in params:
                        args[kw.group(1)] = _literal(kw.group(2))
                    elif pos_index < len(params):
                        args[params[pos_index]] = _literal(piece)
                        pos_index += 1
                    else:
                        return None
            for req in _TOOL_REQUIRED.get(name, ()):
                if req not in args or args[req] in ("", None):
                    return None
            return name, args

    # 2. Check for bare tool name (e.g., "get_screen_elements")
    clean_text = re.sub(r"[^\w\s]", "", text).strip().lower()
    if clean_text in _KNOWN_TOOLS:
        return clean_text, {}

    return None

def _sanitize_reply(text: str) -> str:
    """Never speak raw function names, code, STEP BUDGET, or tool-call syntax out loud."""
    reply = (text or "").strip()
    if not reply:
        return ""
    
    # If it's purely a tool call, return empty string (it was executed, not spoken)
    if _parse_text_tool_call(reply):
        return ""
    
    # Strip out markdown code blocks entirely
    reply = re.sub(r"```[\s\S]*?```", "", reply).strip()
    if not reply:
        return ""
    
    # Strip out common LLM artifacts and tool hints
    if _REPLY_TOOL_HINT_RE.search(reply):
        return ""
        
    # Strip out "STEP BUDGET" or similar meta-instructions
    if re.search(r"\b(step budget|system prompt|output format|hard rules|you are cherry)\b", reply, re.IGNORECASE):
        return ""
        
    # If the reply is just a bare tool name, suppress it
    clean_reply = re.sub(r"[^\w\s]", "", reply).strip().lower()
    if clean_reply in _KNOWN_TOOLS:
        return ""
        
    return reply

# ---------------------------------------------------------------------------
# Observation
# ---------------------------------------------------------------------------
def observe_screen(wait_first: bool = True) -> str:
    if wait_first:
        time.sleep(config.STEP_WAIT_SECONDS)
    try:
        return app_tools.get_screen_elements()
    except Exception as exc:
        return f"(screen observation failed: {exc})"

def _elide_old_snapshots(messages, keep=2) -> None:
    count = 0
    for i in range(len(messages) - 1, -1, -1):
        msg = messages[i]
        if (msg.get("role") == "user" and isinstance(msg.get("content"), str)
                and msg["content"].startswith("Snapshot:")):
            count += 1
            if count > keep:
                messages[i]["content"] = "(older screen snapshot elided)"

# ---------------------------------------------------------------------------
# Agent turn
# ---------------------------------------------------------------------------
def run_agent_turn(command: str, whisper_model) -> str:
    safety.STOP_EVENT.clear()
    app_tools.LAST_LAUNCHED_BROWSER["name"] = None
    overlay_ui.set_status("acting", f"Heard: {command[:44]}")

    prompt = SYSTEM_PROMPT
    if _RECENT_TURNS:
        prompt += "\nRECENT TURNS (oldest first):\n" + "\n".join(_RECENT_TURNS) + "\n"

    messages = [
        {"role": "system", "content": prompt},
        {"role": "user",
         "content": f'User said: "{command}"\n\nSnapshot:\n'
                    + observe_screen(wait_first=False)
                    + "\n\nIf done, reply one short sentence; else ONE tool call."},
    ]
    final_reply = ""
    last_action_key = None
    repeat_count = 0
    nudge_count = 0

    for step in range(1, config.MAX_AGENT_STEPS + 1):
        if safety.STOP_EVENT.is_set():
            final_reply = "Stopped, as you asked."
            break

        log.info("[AGENT] Step %d/%d", step, config.MAX_AGENT_STEPS)
        _elide_old_snapshots(messages, keep=2)

        response = None
        try:
            response = _chat(messages)
        except TypeError:
            try:
                response = _chat(messages, use_tools=False)
            except Exception as exc:
                log.error("[AGENT] Ollama chat error: %s", exc)
        except Exception as exc:
            log.warning("[AGENT] Chat error (%s) - retrying with plain history.", exc)
            messages = _flatten_tool_messages(messages)
            try:
                response = _chat(messages, use_tools=False)
            except Exception as exc2:
                log.error("[AGENT] Ollama chat error: %s", exc2)
        if response is None:
            final_reply = "Sorry, my brain is not responding right now."
            break

        message = _field(response, "message", {}) or {}
        content = _field(message, "content", "") or ""
        tool_calls = _field(message, "tool_calls", None) or []

        name, args = "", {}
        if tool_calls:
            name, args = _parse_tool_call(tool_calls[0])
        else:
            parsed = _parse_text_tool_call(content)
            if parsed:
                name, args = parsed
                log.info("[AGENT] Plain-text tool call detected -> %s %s", name,
                         json.dumps(args, ensure_ascii=False))

        result = ""
        loop_nudged = False

        if not name:
            if tool_calls:
                nudge_count += 1
                if nudge_count >= 3:
                    final_reply = _sanitize_reply(content) \
                        or "I am not sure what to do next."
                    break
                messages.append({"role": "assistant", "content": str(content or "")})
                messages.append({"role": "user",
                                 "content": "Your last response was not a valid tool call. "
                                            "Reply with exactly ONE tool call in the "
                                            "correct JSON format."})
                continue
            final_reply = _sanitize_reply(content) or "Done."
            break

        if not safety.is_safe_to_execute(command, args):
            log.warning("[SAFETY] Refused tool call: %s %s", name, args)
            final_reply = "Sorry, I am not allowed to do that."
            break

        overlay_ui.set_status("acting", f"Acting: {name}...")

        key = name + "|" + json.dumps(args, sort_keys=True, ensure_ascii=False)
        if key == last_action_key:
            repeat_count += 1
        else:
            repeat_count = 1
            last_action_key = key
        if repeat_count >= 3:
            log.warning("[AGENT] Loop detected on %s - nudging.", name)
            messages.append({
                "role": "assistant", "content": str(content or ""),
                "tool_calls": [{"function": {"name": name, "arguments": args}}],
            })
            messages.append({
                "role": "tool",
                "content": "Not executed: you already did this three times.",
            })
            messages.append({"role": "user",
                             "content": "You have repeated the same action. "
                                        "Choose a different tool or finish."})
            last_action_key = None
            repeat_count = 0
            loop_nudged = True

        if not loop_nudged:
            log.info("[AGENT] Action: %s %s",
                     name, json.dumps(args, ensure_ascii=False) if args else "")
            try:
                result = execute_tool(name, args, whisper_model)
            except Exception as exc:
                result = f"{name} failed: {exc}"
            log.info("[AGENT] Result: %s", result)

        if loop_nudged:
            continue

        if safety.STOP_EVENT.is_set():
            final_reply = "Stopped, as you asked."
            break

        messages.append({
            "role": "assistant",
            "content": str(content or ""),
            "tool_calls": [{"function": {"name": name, "arguments": args}}],
        })
        messages.append({"role": "tool", "content": str(result)})
        messages.append({
            "role": "user",
            "content": "Snapshot:\n" + observe_screen()
                       + "\n\nIf done, reply one short sentence; else ONE tool call.",
        })

    if not final_reply:
        final_reply = "I could not finish completely."
    final_reply = _sanitize_reply(final_reply) or "Done."

    try:
        _RECENT_TURNS.append(f"- {str(command)[:60]} -> {str(final_reply)[:60]}")
    except Exception:
        pass
    log.info("[AGENT] Final reply: %s", final_reply)
    return final_reply

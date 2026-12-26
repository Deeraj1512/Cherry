# Cherry - voice.py
# Audio, wake word and TTS.

import asyncio
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import difflib
import hashlib
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import winsound

import edge_tts
import keyboard
import numpy as np
import pygame
import sounddevice as sd
from faster_whisper import WhisperModel

import config
import overlay_ui

log = logging.getLogger("cherry.voice")

EXIT_SENTINEL = "__CHERRY_EXIT__"

QUIT_EVENT = threading.Event()
MUTED = threading.Event()
TALK_REQUEST_EVENT = threading.Event()
ACTING = threading.Event()

WAKE_VARIANTS = (
    "hey cherry", "hey sherry", "hey jerry", "hey harry",
    "hey cheri", "hey cheery", "a cherry", "hi cherry",
    "cherry", "sherry",
)

_HALLUC_SUBSTR = (
    "see you in the next video", "thank you for watching", "thanks for watching",
    "please subscribe", "subtitles by", "amara.org", "[music]", "[applause]", "[laughter]",
)
_HALLUC_EXACT = (
    "", "okay", "ok", "bye", "thank you", "thanks", "mm-hmm", "hmm", "you",
    "so", "the", "please subscribe",
)

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

_scan_pool = ThreadPoolExecutor(max_workers=1)
_pending = {"future": None}

_LAST_SPOKEN = {"text": ""}
_TTS_LOCK = threading.Lock()
_TTS_CACHE_DIR = os.path.join(tempfile.gettempdir(), "cherry_tts")
_TTS_CACHE = {}
_TTS_CACHE_ORDER = []
_TTS_CACHE_LIMIT = 16

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
def load_models():
    wake_model = None
    try:
        log.info("Loading wake Whisper '%s' on CPU (int8)...",
                 config.WAKE_WHISPER_MODEL_NAME)
        # Fix 4: Removed language="en" from WhisperModel constructor to prevent crash
        wake_model = WhisperModel(
            config.WAKE_WHISPER_MODEL_NAME, device="cpu", compute_type="int8"
        )
    except Exception as exc:
        log.warning("Wake model unavailable (%s) - reusing the command model.", exc)

    log.info("Loading Whisper '%s' on CPU (int8)...", config.WHISPER_MODEL_NAME)
    command_model = WhisperModel(
        config.WHISPER_MODEL_NAME, device="cpu", compute_type="int8"
    )
    log.info("Whisper ready (CPU only - GPU left free for Ollama).")
    return (wake_model or command_model), command_model

def load_whisper_model() -> WhisperModel:
    return load_models()[1]

# ---------------------------------------------------------------------------
# Text cleaning / TTS
# ---------------------------------------------------------------------------
def _clean_for_speech(text: str) -> str:
    clean = re.sub(r"<[^>]+>", "", str(text or ""))
    clean = re.sub(r"[*_`#]", "", clean)
    clean = re.sub(r"https?://\S+", "", clean)
    clean = re.sub(r"[A-Za-z]:[^\s]+", "", clean)
    clean = " ".join(clean.split()).strip()
    if len(clean) > 85:
        clean = clean[:82].rstrip() + "..."
    return clean

def _cache_path(spoken: str) -> str:
    os.makedirs(_TTS_CACHE_DIR, exist_ok=True)
    digest = hashlib.md5(
        (config.TTS_VOICE + config.TTS_RATE + config.TTS_PITCH + spoken).encode("utf-8")
    ).hexdigest()
    return os.path.join(_TTS_CACHE_DIR, digest + ".mp3")

def _generate_tts(spoken: str, path: str) -> None:
    async def _generate():
        communicate = edge_tts.Communicate(
            spoken,
            voice=getattr(config, "TTS_VOICE", "en-IN-NeerjaNeural"),
            rate=getattr(config, "TTS_RATE", "+5%"),
            pitch=getattr(config, "TTS_PITCH", "+2Hz"),
        )
        await communicate.save(path)
    asyncio.run(_generate())

def speak(text: str) -> None:
    spoken = _clean_for_speech(text)
    if not spoken:
        return
    print(f"[CHERRY] {spoken}")
    _LAST_SPOKEN["text"] = spoken

    if MUTED.is_set():
        log.info("Muted - skipping TTS playback.")
        return

    with _TTS_LOCK:
        tmp_path = _cache_path(spoken)
        try:
            if not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
                _generate_tts(spoken, tmp_path)
            if spoken not in _TTS_CACHE:
                _TTS_CACHE[spoken] = tmp_path
                _TTS_CACHE_ORDER.append(spoken)
                while len(_TTS_CACHE_ORDER) > _TTS_CACHE_LIMIT:
                    _TTS_CACHE.pop(_TTS_CACHE_ORDER.pop(0), None)
        except Exception as exc:
            log.warning("edge-tts failed (%s) - PowerShell fallback.", exc)
            tmp_path = None

        if tmp_path and os.path.exists(tmp_path):
            try:
                if not pygame.mixer.get_init():
                    pygame.mixer.pre_init(44100, -16, 2, 512)
                    pygame.mixer.init()
                pygame.mixer.music.load(tmp_path)
                pygame.mixer.music.play()
                while pygame.mixer.music.get_busy():
                    time.sleep(0.05)
                pygame.mixer.music.unload()
                return
            except Exception as exc:
                log.warning("pygame playback failed (%s) - falling back.", exc)

        try:
            safe_txt = spoken.replace("'", " ")
            ps_cmd = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "$s.SelectVoiceByHints('Female'); "
                f"$s.Speak('{safe_txt}');"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                timeout=12,
                creationflags=_CREATE_NO_WINDOW,
            )
        except Exception as exc:
            log.error("All TTS paths failed: %s", exc)

# ---------------------------------------------------------------------------
# Transcription
# ---------------------------------------------------------------------------
def _is_echo(text: str) -> bool:
    last = _LAST_SPOKEN.get("text", "")
    if not last:
        return False
    norm = lambda s: re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()
    a, b = norm(text), norm(last)
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() > 0.8

def transcribe(audio: np.ndarray, whisper_model: WhisperModel) -> str:
    if audio is None or len(audio) < int(config.SAMPLE_RATE * 0.35):
        return ""
    try:
        # Fix 4: Added initial_prompt to accurately recognize "Hey Cherry", "Comet browser", etc.
        segments, _info = whisper_model.transcribe(
            audio,
            language="en",
            condition_on_previous_text=False,
            vad_filter=True,
            no_speech_threshold=0.6,
            log_prob_threshold=-0.8,
            initial_prompt="Hey Cherry, open Comet browser, Brave, Chrome, YouTube, WhatsApp, Lohith, Srikant, GITAM."
        )
    except Exception as exc:
        log.error("Whisper transcribe failed: %s", exc)
        return ""

    kept = []
    for seg in segments:
        try:
            no_speech = getattr(seg, "no_speech_prob", 0.0) or 0.0
            log_prob = getattr(seg, "avg_logprob", 0.0) or 0.0
            if no_speech > 0.75 or log_prob < -1.0:
                continue
            kept.append(seg.text.strip())
        except Exception:
            continue
    text = " ".join(part for part in kept if part).strip()
    if not text:
        return ""

    lowered = text.lower().strip()
    if any(phrase in lowered for phrase in _HALLUC_SUBSTR):
        return ""
    normalized = re.sub(r"[^a-z0-9 ]", "", lowered).strip()
    if normalized in _HALLUC_EXACT:
        return ""
    if _is_echo(text):
        return ""
    return text

# ---------------------------------------------------------------------------
# Recording helpers
# ---------------------------------------------------------------------------
def _read_block(stream, size):
    try:
        data, _overflow = stream.read(size)
        return data
    except OverflowError:
        return None
    except Exception as exc:
        log.debug("Mic read issue: %s", exc)
        return None

def _record_push_to_talk() -> np.ndarray:
    frames = []
    print("[LISTENING (Manual Ctrl+Space)...]")
    block = 1024
    with sd.InputStream(
        samplerate=config.SAMPLE_RATE, channels=1, dtype="float32", blocksize=block
    ) as stream:
        while keyboard.is_pressed(config.PUSH_TO_TALK_KEY):
            data = _read_block(stream, block)
            if data is not None:
                frames.append(data.copy())
        tail_end = time.time() + getattr(config, "TAIL_BUFFER_SECONDS", 0.3)
        while time.time() < tail_end:
            data = _read_block(stream, block)
            if data is not None:
                frames.append(data.copy())
    while keyboard.is_pressed(config.PUSH_TO_TALK_KEY):
        time.sleep(0.05)
    if not frames:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(frames)[:, 0]

def _record_command_after_wake(stream: sd.InputStream) -> np.ndarray:
    block = 1600
    frames = []
    heard_speech = False
    silence_start = None
    start_time = time.time()

    while (time.time() - start_time) < config.MAX_COMMAND_SECONDS:
        if keyboard.is_pressed(config.EXIT_KEY) or QUIT_EVENT.is_set():
            return np.zeros(0, dtype=np.float32)
        data = _read_block(stream, block)
        if data is None:
            continue
        chunk = data[:, 0]
        rms = float(np.sqrt(np.mean(chunk ** 2)))

        if not heard_speech:
            if rms >= config.SILENCE_THRESHOLD:
                heard_speech = True
                frames.append(chunk.copy())
            elif (time.time() - start_time) > config.COMMAND_START_WAIT_SECONDS:
                return np.zeros(0, dtype=np.float32)
        else:
            frames.append(chunk.copy())
            if rms >= config.SILENCE_THRESHOLD:
                silence_start = None
            else:
                if silence_start is None:
                    silence_start = time.time()
                elif (time.time() - silence_start) >= config.SILENCE_DURATION_SECONDS:
                    break

    if not frames or not heard_speech:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(frames)

# ---------------------------------------------------------------------------
# Wake word matching
# ---------------------------------------------------------------------------
def _strip_wake_word(text: str) -> tuple:
    cleaned_words = re.sub(r"[^a-zA-Z0-9\s]", " ", str(text or "").lower())
    normalized = " ".join(cleaned_words.split())
    for wake in WAKE_VARIANTS:
        if normalized == wake:
            return True, ""
        if normalized.startswith(wake + " "):
            return True, normalized[len(wake):].strip()
    return False, ""

# ---------------------------------------------------------------------------
# Hands-free listener
# ---------------------------------------------------------------------------
def listen_for_wake_word_and_command(wake_model: WhisperModel,
                                     command_model: WhisperModel = None) -> str:
    command_model = command_model or wake_model
    block_size = 1600
    rolling = deque(maxlen=22)
    wake_rms = float(getattr(config, "WAKE_RMS_THRESHOLD", config.SILENCE_THRESHOLD))
    speech_blocks = 0

    with sd.InputStream(
        samplerate=config.SAMPLE_RATE, channels=1, dtype="float32",
        blocksize=block_size,
    ) as stream:
        while True:
            if QUIT_EVENT.is_set() or keyboard.is_pressed(config.EXIT_KEY):
                return EXIT_SENTINEL

            if keyboard.is_pressed(config.PUSH_TO_TALK_KEY):
                overlay_ui.set_status("recording")
                try:
                    stream.stop()
                except Exception:
                    pass
                return transcribe(_record_push_to_talk(), command_model)

            if TALK_REQUEST_EVENT.is_set():
                TALK_REQUEST_EVENT.clear()
                overlay_ui.set_status("recording")
                winsound.Beep(880, 120)
                return transcribe(_record_command_after_wake(stream), command_model)

            data = _read_block(stream, block_size)
            if data is None:
                continue
            mono = data[:, 0].copy()

            if MUTED.is_set():
                rolling.clear()
                speech_blocks = 0
                overlay_ui.set_status("muted")
                continue

            if not ACTING.is_set():
                overlay_ui.set_status("listening")

            rolling.append(mono)
            rms = float(np.sqrt(np.mean(mono ** 2)))
            if rms >= wake_rms:
                speech_blocks += 1
            else:
                speech_blocks = max(0, speech_blocks - 1)

            future = _pending.get("future")
            if future is not None and future.done():
                _pending["future"] = None
                heard = ""
                try:
                    heard = future.result()
                except Exception as exc:
                    log.warning("Wake scan failed: %s", exc)
                if heard:
                    triggered, inline = _strip_wake_word(heard)
                    if triggered:
                        rolling.clear()
                        speech_blocks = 0
                        if inline and (
                            len(inline.split()) >= 2
                            or inline.strip().lower() in config.STOP_WORDS
                        ):
                            winsound.Beep(880, 100)
                            return inline
                        print("[WAKE] 'Hey Cherry' detected - listening for your command...")
                        overlay_ui.set_status("recording")
                        winsound.Beep(880, 140)
                        return transcribe(_record_command_after_wake(stream),
                                          command_model)

            if (_pending.get("future") is None
                    and speech_blocks >= config.WAKE_SCAN_MIN_SPEECH_BLOCKS
                    and len(rolling) == rolling.maxlen):
                window_audio = np.concatenate(list(rolling))
                _pending["future"] = _scan_pool.submit(transcribe, window_audio,
                                                       wake_model)
                speech_blocks = 0

"""
Cherry - config.py

Every tunable constant of the Cherry desktop voice agent (Windows 11).
Hardware target: i5 12th Gen + RTX 3050 (4 GB) + 16 GB RAM.
Whisper runs on CPU (int8) so the whole GPU stays reserved for Ollama.

Audit alignment: P-05 keyword classes (folders/files are LEGAL again per
Rule 1), C-3 confirm window, C-4 no dead constants, C-5 step budget, B-2
Ollama sampling/context options, V-3 dual Whisper models.

Latest round (cherry.log bug fixes + OpenSky overlay):
- WAKE_WHISPER_MODEL_NAME "tiny" -> "tiny.en" (English-only, far more
  accurate for "Hey Cherry" with Indian English accents).
- WAKE_RMS_THRESHOLD 0.006 + 3 speech blocks (0.3 s) -> triggers fast
  without shouting.
- Ollama auto-start keys for main.py (no more "Failed to connect" after a
  laptop reboot).
- Overlay UI constants for the floating top bar / confirm toast.
"""

# ---------------------------------------------------------------------------
# Identity & voice
# ---------------------------------------------------------------------------
AGENT_NAME = "Cherry"
TTS_VOICE = "en-IN-NeerjaNeural"   # pleasant Indian female voice (edge-tts)
TTS_RATE = "+5%"
TTS_PITCH = "+2Hz"

# ---------------------------------------------------------------------------
# Audio / recording (16 kHz mono float32 everywhere)  [C-4: voice.py reads
# these values - nothing is hardcoded there any more]
# ---------------------------------------------------------------------------
SAMPLE_RATE = 16000
MIN_RECORD_SECONDS = 0.4           # ignore accidental ultra-short presses
TAIL_BUFFER_SECONDS = 0.3          # extra capture after Ctrl+Space release

# ---------------------------------------------------------------------------
# Hands-free wake word ("Hey Cherry") - threaded scanning per Patch P-04
# ---------------------------------------------------------------------------
WAKE_WORDS = ("hey cherry", "cherry")
WAKE_ROLLING_SECONDS = 2.2         # rolling window scanned for the wake word
# BUG FIX (cherry.log): wake scans used the multilingual "tiny" model and a
# loud 0.5 s / RMS 0.012 gate, so "Hey Cherry" often needed a shout. The
# English-only model with a gentle 0.3 s / RMS 0.006 gate recognises it
# first try, even with Indian English accents.
WAKE_RMS_THRESHOLD = 0.006         # gentle speech gate for wake scanning
WAKE_SCAN_MIN_SPEECH_BLOCKS = 3    # 3 x 0.1 s blocks = 0.3 s of speech
SILENCE_THRESHOLD = 0.012          # command recording (unchanged)
COMMAND_START_WAIT_SECONDS = 3.5   # wait for speech to start after the beep
SILENCE_DURATION_SECONDS = 1.3     # stop recording after this much quiet
MAX_COMMAND_SECONDS = 12.0         # hard cap for one spoken command

# ---------------------------------------------------------------------------
# Whisper models (V-3 split): tiny int8 just spots "Hey Cherry" fast;
# small int8 transcribes the real command + confirmations. Both CPU-only.
# ---------------------------------------------------------------------------
WHISPER_MODEL_NAME = "small"
WAKE_WHISPER_MODEL_NAME = "tiny.en"   # BUG FIX: English-only tiny.en >> tiny

# ---------------------------------------------------------------------------
# Manual fallback & exit keys
# ---------------------------------------------------------------------------
PUSH_TO_TALK_KEY = "ctrl+space"    # hold to talk (manual fallback)
EXIT_KEY = "esc"                   # press to quit Cherry

# ---------------------------------------------------------------------------
# Models / LLM
# ---------------------------------------------------------------------------
OLLAMA_MODEL_NAME = "qwen2.5:3b"   # local LLM on the RTX 3050 via Ollama
OLLAMA_TIMEOUT_SECONDS = 90        # B-2: client timeout - chat may not hang
# BUG FIX (cherry.log): after a reboot Ollama may not be running yet.
# main.py pings /api/tags and auto-starts `ollama serve` when needed.
OLLAMA_TAGS_URL = "http://127.0.0.1:11434/api/tags"
OLLAMA_STARTUP_WAIT_SECONDS = 5.0  # max wait for `ollama serve` to come up
# B-2 tuning for qwen2.5:3b (Section 5 #4)
OLLAMA_TEMPERATURE = 0.1
OLLAMA_NUM_CTX = 8192
OLLAMA_NUM_PREDICT = 220
OLLAMA_REPEAT_PENALTY = 1.1
OLLAMA_TOP_K = 20

# ---------------------------------------------------------------------------
# Agent loop (Observe -> Act -> Verify)
# ---------------------------------------------------------------------------
MAX_AGENT_STEPS = 10               # C-5: flagship WhatsApp flow needs 5+ steps
STEP_WAIT_SECONDS = 1.5            # observe_screen() pause between steps
OBSERVATION_MAX_ELEMENTS = 35
CONFIRM_TIMEOUT_SECONDS = 7.0      # C-3: TTS question itself takes ~2.5 s

# Words that mean "stop the current task" when Cherry is mid-turn (P-08/B-4)
STOP_WORDS = ("stop", "cancel", "abort", "never mind", "nevermind")

# ---------------------------------------------------------------------------
# App launching / focus engine (A-2, A-3)
# ---------------------------------------------------------------------------
LAUNCH_FOCUS_TIMEOUT_SECONDS = 8.0

# Alias -> (shell: path to open, expected window-title hint)
KNOWN_FOLDERS = {
    "downloads": ("shell:Downloads", "Downloads"),
    "documents": ("shell:Personal", "Documents"),
    "pictures": ("shell:Pictures", "Pictures"),
    "desktop": ("shell:Desktop", "Desktop"),
    "music": ("shell:Music", "Music"),
    "videos": ("shell:Videos", "Videos"),
}

# Same aliases -> filesystem paths (used by list_files for mtime sorting)
KNOWN_FOLDER_PATHS = {
    "downloads": "~/Downloads",
    "documents": "~/Documents",
    "pictures": "~/Pictures",
    "desktop": "~/Desktop",
    "music": "~/Music",
    "videos": "~/Videos",
}

# ---------------------------------------------------------------------------
# Browser (BR-3): when Cherry launches a browser app, URLs open in THAT
# browser instead of the OS default. Empty string = always OS default.
# ---------------------------------------------------------------------------
PREFERRED_BROWSER = ""

YT_LOAD_WAIT_SECONDS = 3.5         # wait for YouTube results to render
TOP_BROWSER_CHROME_MAX_Y = 140     # ignore browser tabs/address bar above this y

# NOTE: "whatsapp" is intentionally NOT here - it is opened as a desktop app.
COMMON_SITES = {
    "google": "https://www.google.com",
    "chatgpt": "https://chatgpt.com",
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "maps": "https://maps.google.com",
    "github": "https://github.com",
    "gitam": "https://www.gitam.edu",
    "getham": "https://www.gitam.edu",
    "gitam portal": "https://www.gitam.edu",
    "getham portal": "https://www.gitam.edu",
}

# ---------------------------------------------------------------------------
# OCR snapshots (Section 6): CPU-only merge of pixel text into the UIA
# snapshot. Primary engine = Windows.Media.Ocr (winsdk), fallback =
# rapidocr-onnxruntime. Both are optional - Cherry runs fine without them.
# ---------------------------------------------------------------------------
USE_OCR_SNAPSHOTS = True
OCR_MAX_ENTRIES = 20

# ---------------------------------------------------------------------------
# Overlay UI - OpenSky-style floating top bar + bottom-right confirm toast
# ---------------------------------------------------------------------------
OVERLAY_BAR_WIDTH = 480
OVERLAY_BAR_HEIGHT = 46

# ---------------------------------------------------------------------------
# Safety keyword classes (Patch P-05) - replaces the old RESTRICTED_KEYWORDS.
# There is deliberately NO list of folders, apps or media extensions any
# more (Rule 1). These three classes are checked against the spoken command
# + serialized tool args + the active window title.
# ---------------------------------------------------------------------------
FINANCIAL_KEYWORDS = (
    "bank", "upi", "payment", "pay now", "paynow", "checkout", "wallet",
    "credit card", "debit card", "credit/debit", "transaction", "otp",
    "cvv", "gpay", "google pay", "phonepe", "paytm", "amazon pay",
    "razorpay", "buy now", "place order", "billing", "net banking", "netbanking",
)
CREDENTIAL_KEYWORDS = (
    "password", "passcode", "pin number", "aadhaar", "aadhar", "pan card",
)
DESTRUCTIVE_FILE_KEYWORDS = (
    "delete", "permanently remove", "format ", "erase ", "empty the", "wipe ",
)
# Tiny hard-block class for system utilities that can brick Windows when
# automated blindly. Normal apps (powershell, settings, task manager, ...)
# are NOT blocked - Rule 1 stays intact.
SYSTEM_TOOL_KEYWORDS = (
    "regedit", "registry editor", "group policy", "gpedit", "diskpart",
    "bcdedit", "format c:",
)

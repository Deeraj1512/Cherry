# Cherry - config.py
# Every tunable constant of the Cherry desktop voice agent (Windows 11).
# Hardware target: i5 12th Gen + RTX 3050 (4 GB) + 16 GB RAM.
# Whisper runs on CPU (int8) so the whole GPU stays reserved for Ollama.

# ---------------------------------------------------------------------------
# Identity & voice
# ---------------------------------------------------------------------------
AGENT_NAME = "Cherry"
TTS_VOICE = "en-IN-NeerjaNeural"   # pleasant Indian female voice (edge-tts)
TTS_RATE = "+5%"
TTS_PITCH = "+2Hz"

# ---------------------------------------------------------------------------
# Audio / recording (16 kHz mono float32 everywhere)
# ---------------------------------------------------------------------------
SAMPLE_RATE = 16000
MIN_RECORD_SECONDS = 0.4           # ignore accidental ultra-short presses
TAIL_BUFFER_SECONDS = 0.3          # extra capture after Ctrl+Space release

# ---------------------------------------------------------------------------
# Hands-free wake word ("Hey Cherry") - threaded scanning
# ---------------------------------------------------------------------------
WAKE_WORDS = ("hey cherry", "cherry")
WAKE_ROLLING_SECONDS = 2.2         # rolling window scanned for the wake word
WAKE_RMS_THRESHOLD = 0.006         # gentle speech gate for wake scanning
WAKE_SCAN_MIN_SPEECH_BLOCKS = 3    # 3 x 0.1 s blocks = 0.3 s of speech
SILENCE_THRESHOLD = 0.012          # command recording
COMMAND_START_WAIT_SECONDS = 3.5   # wait for speech to start after the beep
SILENCE_DURATION_SECONDS = 1.3     # stop recording after this much quiet
MAX_COMMAND_SECONDS = 12.0         # hard cap for one spoken command

# ---------------------------------------------------------------------------
# Whisper models: "base" for wake (fast, reliable for Indian English), 
# "small" for commands. Both CPU-only (int8) to save VRAM for Ollama.
# ---------------------------------------------------------------------------
WHISPER_MODEL_NAME = "small"
WAKE_WHISPER_MODEL_NAME = "base"   # Upgraded from tiny.en for reliable "Hey Cherry"

# ---------------------------------------------------------------------------
# Manual fallback & exit keys
# ---------------------------------------------------------------------------
PUSH_TO_TALK_KEY = "ctrl+space"    # hold to talk (manual fallback)
EXIT_KEY = "esc"                   # press to quit Cherry

# ---------------------------------------------------------------------------
# Models / LLM
# ---------------------------------------------------------------------------
OLLAMA_MODEL_NAME = "qwen2.5:3b"   # local LLM on the RTX 3050 via Ollama
OLLAMA_TIMEOUT_SECONDS = 90        # client timeout - chat may not hang
OLLAMA_TAGS_URL = "http://127.0.0.1:11434/api/tags"
OLLAMA_STARTUP_WAIT_SECONDS = 5.0  # max wait for `ollama serve` to come up
# Tuning for qwen2.5:3b
OLLAMA_TEMPERATURE = 0.1
OLLAMA_NUM_CTX = 8192
OLLAMA_NUM_PREDICT = 220
OLLAMA_REPEAT_PENALTY = 1.1
OLLAMA_TOP_K = 20

# ---------------------------------------------------------------------------
# Agent loop (Observe -> Act -> Verify)
# ---------------------------------------------------------------------------
MAX_AGENT_STEPS = 10               
STEP_WAIT_SECONDS = 1.5            # observe_screen() pause between steps
OBSERVATION_MAX_ELEMENTS = 35
CONFIRM_TIMEOUT_SECONDS = 7.0      # TTS question itself takes ~2.5 s

# Words that mean "stop the current task" when Cherry is mid-turn
STOP_WORDS = ("stop", "cancel", "abort", "never mind", "nevermind")

# ---------------------------------------------------------------------------
# App launching / focus engine
# ---------------------------------------------------------------------------
LAUNCH_FOCUS_TIMEOUT_SECONDS = 8.0

KNOWN_FOLDERS = {
    "downloads": ("shell:Downloads", "Downloads"),
    "documents": ("shell:Personal", "Documents"),
    "pictures": ("shell:Pictures", "Pictures"),
    "desktop": ("shell:Desktop", "Desktop"),
    "music": ("shell:Music", "Music"),
    "videos": ("shell:Videos", "Videos"),
}

KNOWN_FOLDER_PATHS = {
    "downloads": "~/Downloads",
    "documents": "~/Documents",
    "pictures": "~/Pictures",
    "desktop": "~/Desktop",
    "music": "~/Music",
    "videos": "~/Videos",
}

# ---------------------------------------------------------------------------
# Browser: when Cherry launches a browser app, URLs open in THAT browser.
# ---------------------------------------------------------------------------
PREFERRED_BROWSER = ""
YT_LOAD_WAIT_SECONDS = 3.5         # wait for YouTube results to render
TOP_BROWSER_CHROME_MAX_Y = 140     # ignore browser tabs/address bar above this y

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
# OCR snapshots: CPU-only merge of pixel text into the UIA snapshot.
# ---------------------------------------------------------------------------
USE_OCR_SNAPSHOTS = True
OCR_MAX_ENTRIES = 20

# ---------------------------------------------------------------------------
# Overlay UI - OpenSky-style floating top bar + bottom-right confirm toast
# ---------------------------------------------------------------------------
OVERLAY_BAR_WIDTH = 390
OVERLAY_BAR_HEIGHT = 38

# ---------------------------------------------------------------------------
# Safety keyword classes - Uses whole-word regex matching (\b...\b) in safety.py
# Removed short ambiguous substrings like "pay" or "card" to prevent false 
# positives (e.g., "play" matching "pay", or "party" matching "pay").
# ---------------------------------------------------------------------------
FINANCIAL_KEYWORDS = (
    r"\bbank\b", r"\bupi\b", r"\bpay now\b", r"\bgpay\b", r"\bgoogle pay\b",
    r"\bphonepe\b", r"\bpaytm\b", r"\bamazon pay\b", r"\brazorpay\b",
    r"\bcheckout\b", r"\bnet banking\b", r"\bnetbanking\b", r"\bcvv\b",
    r"\botp\b", r"\bbuy now\b", r"\bplace order\b", r"\bbilling\b",
)
CREDENTIAL_KEYWORDS = (
    r"\bpassword\b", r"\bpasscode\b", r"\bpin number\b", r"\baadhaar\b",
    r"\baadhar\b", r"\bpan card\b",
)
DESTRUCTIVE_FILE_KEYWORDS = (
    r"\bdelete\b", r"\bpermanently remove\b", r"\bformat \b", r"\berase \b",
    r"\bempty the\b", r"\bwipe \b",
)
SYSTEM_TOOL_KEYWORDS = (
    r"\bregedit\b", r"\bregistry editor\b", r"\bgroup policy\b", r"\bgpedit\b",
    r"\bdiskpart\b", r"\bbcdedit\b", r"\bformat c:\b",
)

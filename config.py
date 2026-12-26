# Persona & TTS
AGENT_NAME = "Cherry"
TTS_VOICE = "en-IN-NeerjaNeural"
TTS_RATE = "+5%"
TTS_PITCH = "+2Hz"

# Models & Audio
OLLAMA_MODEL = "qwen2.5:3b"
OLLAMA_URL = "http://127.0.0.1:11434"
WHISPER_MODEL = "small"
SAMPLE_RATE = 16000
PUSH_TO_TALK_KEY = "ctrl+space"
WAKE_VARIANTS = ("hey cherry", "hey sherry", "hey jerry", "hey harry", "hey cheri", "hey cheery", "hi cherry", "a cherry", "cherry", "sherry")
WAKE_RMS_THRESHOLD = 0.008
SILENCE_DURATION = 1.4
CONFIRM_TIMEOUT_SECONDS = 7.0

# Blue UI Colors
UI_BG = "#0F172A"
UI_SURFACE = "#1E293B"
UI_BLUE = "#3B82F6"
UI_CYAN = "#06B6D4"
UI_GREEN = "#22C55E"
UI_AMBER = "#F59E0B"
UI_TEXT = "#F8FAFC"
UI_MUTED = "#94A3B8"

# Common Sites
COMMON_SITES = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "chatgpt": "https://chat.openai.com",
    "github": "https://github.com",
    "maps": "https://maps.google.com",
    "gitam": "https://www.gitam.edu",
    "getham": "https://www.gitam.edu",
    "gitam portal": "https://www.gitam.edu",
    "getham portal": "https://www.gitam.edu"
}

# Safety & Confirmation
FINANCIAL_KEYWORDS = [
    "bank", "net banking", "netbanking", "upi", "pay now", "paynow", "gpay", 
    "google pay", "phonepe", "paytm", "amazon pay", "razorpay", "checkout", 
    "wallet", "credit card", "debit card", "cvv", "otp", "buy now", "place order"
]

RISKY_ACTIONS = [
    "send", "submit", "download", "install", "save", "save as", "delete", 
    "remove", "permanently", "log in", "login", "sign in"
]
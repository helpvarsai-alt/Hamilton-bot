# ==========================================================
# config.py — Hamilton Study AI
# Single source of truth.
# ==========================================================

import os

# ----------------------------------------------------------
# SECRETS — read from the environment, never hardcoded.
#   Local  : put them in a .env file next to this file (see
#            .env.example). .env is gitignored.
#   Render : Dashboard -> your service -> Environment
#            TELEGRAM_TOKEN, GROQ_API_KEY_1..N, GEMINI_API_KEY_1..N
# ----------------------------------------------------------

def _load_dotenv(path=".env"):
    """Minimal .env loader: KEY=VALUE per line. Real env vars win."""
    _base = os.path.dirname(os.path.abspath(__file__))
    for _candidate in (os.path.join(_base, path), path):
        try:
            with open(_candidate, encoding="utf-8") as _fh:
                for _raw in _fh:
                    _line = _raw.strip()
                    if not _line or _line.startswith("#") or "=" not in _line:
                        continue
                    _k, _v = _line.split("=", 1)
                    _k = _k.strip()
                    _v = _v.strip().strip('"').strip("'")
                    if _k and _k not in os.environ:
                        os.environ[_k] = _v
            break
        except (FileNotFoundError, IsADirectoryError, PermissionError):
            continue


_load_dotenv()

# Durable user data: Render wipes the disk on every deploy, so pull the
# small user files back from Turso before anything reads them.
try:
    import durable_store as _durable
    _durable.boot()
except Exception as _durable_error:
    print("\u26a0\ufe0f durable store unavailable: %s" % _durable_error)


def _env_secret(name):
    return (os.environ.get(name) or "").strip()


def _env_key_ring(name, max_keys=8):
    """PREFIX and PREFIX_1..PREFIX_max_keys, empties dropped, order kept."""
    _keys = []
    _single = _env_secret(name)
    if _single:
        _keys.append(_single)
    for _i in range(1, max_keys + 1):
        _v = _env_secret("%s_%d" % (name, _i))
        if _v:
            _keys.append(_v)
    return _keys


TELEGRAM_TOKEN = _env_secret("TELEGRAM_TOKEN")

# Shared AI keys were removed on purpose: every user now brings their own
# free Gemini key, stored in their profile and used only for their own
# requests (see user_ai_keys.py and /apikey). The names stay defined so
# older imports keep working, but there is nothing to rotate.
GROQ_KEYS = []
GEMINI_KEYS = []

if not TELEGRAM_TOKEN:
    print("⚠️ TELEGRAM_TOKEN is not set — add it to .env (local) or Render → Environment.")
print("🔑 AI keys are per-user (BYOK). Users add theirs with /apikey.")

ADMIN_CHAT_ID = 8857708587
ADMIN_UNBLOCK_CODE = "HK-MASTER-2026-X9"

# ----------------------------------------------------------
# EXAMS
# ----------------------------------------------------------
EXAM_OPTIONS = {"A": "JEE_ADV", "B": "JEE_MAIN", "C": "EAMCET"}

EXAM_NAMES = {
    "JEE_ADV": "JEE Advanced",
    "JEE_MAIN": "JEE Mains",
    "EAMCET": "EAMCET",
}

EXAM_MD = {
    "JEE_ADV":  (5, 18),
    "JEE_MAIN": (1, 22),
    "EAMCET":   (5, 5),
}

MAX_MARKS = {
    "JEE_ADV": 360,
    "JEE_MAIN": 300,
    "EAMCET": 160,
}

DURATION_MIN = {
    "JEE_ADV": 180,
    "JEE_MAIN": 180,
    "EAMCET": 180,
}

# ----------------------------------------------------------
# PAPER PATTERNS (used in Test mode - fixed counts)
# ----------------------------------------------------------
PAPER_PATTERN = {
    "JEE_MAIN": {
        "Physics":   {"MCQ": 20, "Numerical": 5},
        "Chemistry": {"MCQ": 20, "Numerical": 5},
        "Maths":     {"MCQ": 20, "Numerical": 5},
    },
    "JEE_ADV": {
        "Physics":   {"MCQ": 4, "Multi": 4, "Numerical": 6, "Match": 3},
        "Chemistry": {"MCQ": 4, "Multi": 4, "Numerical": 6, "Match": 3},
        "Maths":     {"MCQ": 4, "Multi": 4, "Numerical": 6, "Match": 3},
    },
    "EAMCET": {
        "Maths":     {"MCQ": 80},
        "Physics":   {"MCQ": 40},
        "Chemistry": {"MCQ": 40},
    },
}

MARKING = {
    "JEE_MAIN": {"MCQ": 4, "MCQ_wrong": -1, "Numerical": 4, "Numerical_wrong": 0},
    "JEE_ADV":  {"MCQ": 3, "MCQ_wrong": -1,
                 "Multi": 4, "Multi_partial": 2, "Multi_wrong": -2,
                 "Numerical": 4, "Numerical_wrong": 0,
                 "Match": 3, "Match_wrong": -1},
    "EAMCET":   {"MCQ": 1, "MCQ_wrong": 0},
}

# ----------------------------------------------------------
# PATHS
# ----------------------------------------------------------
KEYS_FILE = "keys.json"
PROFILE_DIR = "profiles"
BOOKMARK_DIR = "bookmarks"
DATA_DIR = "data"
USER_ID_FILE = "data/user_ids.json"
SVG_TEMP_DIR = "svg_temp"

# ----------------------------------------------------------
# LIMITS
# ----------------------------------------------------------
TELEGRAM_MSG_LIMIT = 4000
STRIKE_LIMIT = 10
BLOCK_MINUTES = 60
MAX_FUTURE_YEARS = 3
AUTO_DELETE_DAYS_AFTER_EXAM = 10

# ----------------------------------------------------------
# HEALTH FORMULA
# ----------------------------------------------------------
HEALTH_PRIOR_ATTEMPTS = 8
HEALTH_PRIOR_CORRECT = 2
HEALTH_ACCURACY_WEIGHT = 0.85
HEALTH_SPEED_WEIGHT = 0.15

# ----------------------------------------------------------
# PRICING (₹600 per year / ₹300 per 3 months)
# ----------------------------------------------------------
PRICE_UNIVERSAL = 600
PRICE_3_MONTHS = 300
PRICING_NOTE = "_₹600 per year or ₹300 per 3 months. Any exam. Fixed price._"
WHATSAPP_CONTACT = "+91 80742 31426"

# ----------------------------------------------------------
# SOURCE MIX
# ----------------------------------------------------------
SOURCE_MIX_BASE = {"material": 50, "pyq": 30, "ai": 20}
SOURCE_MIX_HIGH_PERF = {"material": 45, "pyq": 20, "ai": 35}
SOURCE_MIX_LOW_PERF = {"material": 55, "pyq": 35, "ai": 10}

MATERIAL_NAMES = [
    "Cengage", "DC Pandey", "HC Verma", "Pearson",
    "Arihant", "OP Tandon", "MS Chouhan", "JD Lee",
]

# ----------------------------------------------------------
# SVG
# ----------------------------------------------------------
SVG_ENABLED = True
SVG_MAX_WIDTH = 900
SVG_CONVERT_CMD = "rsvg-convert"
SVG_TIMEOUT = 20

SVG_COLOR_GREEN = "#28a745"
SVG_COLOR_YELLOW = "#ffc107"
SVG_COLOR_ORANGE = "#fd7e14"
SVG_COLOR_RED = "#dc3545"
SVG_COLOR_BG = "#0a0a1a"
SVG_COLOR_TEXT = "#ffffff"
SVG_COLOR_ACCENT = "#00d4ff"
SVG_LOGO_COLOR = "#c9a961"

# ----------------------------------------------------------
# USER IDs
# ----------------------------------------------------------
USER_ID_PREFIX = "HKU-"
USER_ID_DIGITS = 6


if __name__ == "__main__":
    print("config.py OK")
    print("Exams:", list(EXAM_NAMES.keys()))
    print("Price:", PRICE_UNIVERSAL)
    print("Admin:", ADMIN_CHAT_ID)

# ==========================================================
# ADMIN PANEL CODE (super random — change anytime)
# ==========================================================
ADMIN_PANEL_CODE = "HK PRIMARY ADMIN ACCESS CODE HEMANTH KRISHNA PUBLICATIONS 2026 VERIFY"


# ==========================================================
# STICKER / ANIMATION CONFIG (Stage 1 - default OFF)
# ==========================================================
ENABLE_STICKERS = False
STICKER_IDS = {}

SUB_ADMIN_CODE = "HK SUBADMIN READ ONLY OBSERVER ACCESS VERIFY TOKEN KRISHNA PUBLICATIONS 2026"

SUB_ADMIN_VERIFY_CODE = "KRISHNA-GATE-7X4M9P2V8K1Q6W3N5B9T2R7L4D8A1E6Z3Y9J5H2C7F4"

ADMIN_NAME = "Gokarnam Muni Krishna Vamsi"

ADMIN_PRIVACY_CODE = "7032617894kv"

ADMIN_RESET_KEY = "7989273331kv8074231426"

ADMIN_CONFIG_FILE = "admin_config.json"

ADMIN_AUDIT_FILE = "admin_audit.log"

ADMIN_SESSION_MINUTES = 30

ADMIN_ONLINE_MINUTES = 5

LOCKIN_GENERATOR_CODE = "7032617894kv@ast"

SESSION_IDLE_MINUTES = 5

TWO_WAY_CHAT_TIMEOUT_MIN = 30

NEW_USERS_FILE = "new_users.json"

BROADCASTS_FILE = "broadcasts.json"

ADMIN_LOG_FILE = "admin_devices.log"

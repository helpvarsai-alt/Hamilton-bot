import sys
# ==========================================================
# bot.py — Chunk 1: Foundation
# ==========================================================

import telebot
import json
import os
import time
import threading
import random
from datetime import datetime, timedelta

import config
import ai_client
import health
import exam_engine
import svg_renderer
import svg_templates
import timer_manager

TELEGRAM_TOKEN = config.TELEGRAM_TOKEN
ADMIN_CHAT_ID = config.ADMIN_CHAT_ID
ADMIN_UNBLOCK_CODE = config.ADMIN_UNBLOCK_CODE
ADMIN_PANEL_CODE = config.ADMIN_PANEL_CODE
EXAM_OPTIONS = config.EXAM_OPTIONS
EXAM_NAMES = config.EXAM_NAMES
EXAM_MD = config.EXAM_MD
MAX_MARKS = config.MAX_MARKS
DURATION_MIN = config.DURATION_MIN
PAPER_PATTERN = config.PAPER_PATTERN
MAX_FUTURE_YEARS = config.MAX_FUTURE_YEARS
KEYS_FILE = config.KEYS_FILE
PROFILE_DIR = config.PROFILE_DIR
BOOKMARK_DIR = config.BOOKMARK_DIR
USER_ID_FILE = config.USER_ID_FILE
TELEGRAM_MSG_LIMIT = config.TELEGRAM_MSG_LIMIT
STRIKE_LIMIT = config.STRIKE_LIMIT
BLOCK_MINUTES = config.BLOCK_MINUTES
SVG_ENABLED = config.SVG_ENABLED
PRICE_UNIVERSAL = config.PRICE_UNIVERSAL
PRICING_NOTE = config.PRICING_NOTE
WHATSAPP_CONTACT = config.WHATSAPP_CONTACT

bot = telebot.TeleBot(TELEGRAM_TOKEN)



# Test engine state
bot._match_sessions = {}

bot._test_numerical_state = {}

os.makedirs(PROFILE_DIR, exist_ok=True)
os.makedirs(BOOKMARK_DIR, exist_ok=True)
os.makedirs(os.path.dirname(USER_ID_FILE), exist_ok=True)

PRELOAD_QUEUE = {}
PENDING_NUMERICAL = {}
_QGEN_RETRIES = {}
WAITING_DOUBT = {}


# ==========================================================
# PROFILE I/O
# ==========================================================
def load_profile(uid):
    path = os.path.join(PROFILE_DIR, f"{uid}.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None


def save_profile(uid, profile):
    path = os.path.join(PROFILE_DIR, f"{uid}.json")
    with open(path, "w") as f:
        json.dump(profile, f, indent=2, ensure_ascii=False)


def new_profile():
    return {
        "secured": False,
        "name": None,
        "institute": None,
        "level": None,
        "exams": [],
        "priority": None,
        "priority_pct": 100,
        "target_year": None,
        "target_marks": {},
        "selected_chapters": {},
        "subtopic_stats": {},
        "onboarding_step": "name",
        "behavior": {"strikes": 0, "blocked_until": None},
        "strikes_total": 0,
        "blocks_total": 0,
        "api_calls_total": 0,
        "last_strike_at": None,
        "last_block_at": None,
        "leaderboard_optin": True,
        "story_shown": False,
        "no_key_attempts": 0,
        "hku_id": None,
        "activation_key": None,
        "key_expired": False,
        "_practice_active": False,
        "_practice_exam": None,
        "_practice_level": "medium",
        "created_at": datetime.now().isoformat(),
    }


def get_or_create_profile(uid):
    p = load_profile(uid)
    if p:
        return p
    return new_profile()


# ==========================================================
# USER IDs (HKU-XXXXXX)
# ==========================================================
def _load_user_ids():
    if not os.path.exists(USER_ID_FILE):
        return {"counter": 0, "mapping": {}}
    try:
        with open(USER_ID_FILE) as f:
            return json.load(f)
    except Exception:
        return {"counter": 0, "mapping": {}}


def _save_user_ids(data):
    with open(USER_ID_FILE, "w") as f:
        json.dump(data, f, indent=2)


def allocate_user_id(uid):
    data = _load_user_ids()
    uid_str = str(uid)
    if uid_str in data["mapping"]:
        return data["mapping"][uid_str]
    data["counter"] += 1
    new_id = f"{config.USER_ID_PREFIX}{str(data['counter']).zfill(config.USER_ID_DIGITS)}"
    data["mapping"][uid_str] = new_id
    _save_user_ids(data)
    return new_id


def find_user_by_hku_id(hku_id):
    data = _load_user_ids()
    for uid_str, stored in data["mapping"].items():
        if stored == hku_id:
            return uid_str
    return None


# ==========================================================
# KEYS
# ==========================================================
def load_keys():
    all_keys = {}
    # Read Admin generated keys
    if os.path.exists("data/keys.json"):
        try:
            with open("data/keys.json") as f:
                all_keys.update(json.load(f))
        except: pass
    # Read Store AI generated keys
    if os.path.exists("data/paid_keys.json"):
        try:
            with open("data/paid_keys.json") as f:
                all_keys.update(json.load(f))
        except: pass
    return all_keys

def is_valid_key(key):
    return key.strip() in load_keys()


# ==========================================================
# STRIKE / BLOCK
# ==========================================================
def check_blocked(uid):
    p = load_profile(uid)
    if not p:
        return False, 0
    bu = p.get("behavior", {}).get("blocked_until")
    if not bu:
        return False, 0
    try:
        dt = datetime.fromisoformat(bu)
    except Exception:
        return False, 0
    if datetime.now() < dt:
        secs = int((dt - datetime.now()).total_seconds())
        return True, f"{secs // 60} min {secs % 60} sec"
    p["behavior"]["blocked_until"] = None
    p["behavior"]["strikes"] = 0
    save_profile(uid, p)
    return False, 0


def register_strike(uid):
    p = load_profile(uid)
    if not p:
        return False, None
    p.setdefault("behavior", {"strikes": 0, "blocked_until": None})
    p["behavior"]["strikes"] = p["behavior"].get("strikes", 0) + 1
    p["strikes_total"] = p.get("strikes_total", 0) + 1
    p["last_strike_at"] = datetime.now().isoformat()
    if p["behavior"]["strikes"] >= STRIKE_LIMIT:
        until = datetime.now() + timedelta(minutes=BLOCK_MINUTES)
        p["behavior"]["blocked_until"] = until.isoformat()
        p["blocks_total"] = p.get("blocks_total", 0) + 1
        p["last_block_at"] = datetime.now().isoformat()
        save_profile(uid, p)
        return True, BLOCK_MINUTES
    save_profile(uid, p)
    return False, None


# ==========================================================
# SAFE SEND / EDIT / PHOTO
# ==========================================================

# ==========================================================
# Persistent usage tracking helpers
# ==========================================================
def record_strike_total(uid):
    p = load_profile(uid)
    if not p: return 0
    p["strikes_total"] = p.get("strikes_total", 0) + 1
    p["last_strike_at"] = datetime.now().isoformat()
    save_profile(uid, p)
    return p["strikes_total"]

def record_block_total(uid):
    p = load_profile(uid)
    if not p: return 0
    p["blocks_total"] = p.get("blocks_total", 0) + 1
    p["last_block_at"] = datetime.now().isoformat()
    save_profile(uid, p)
    return p["blocks_total"]

DAILY_USAGE_FILE = "daily_usage.json"

def _load_daily():
    if not os.path.exists(DAILY_USAGE_FILE):
        return {}
    try:
        with open(DAILY_USAGE_FILE) as f:
            return json.load(f)
    except Exception:
        return {}

def _save_daily(data):
    try:
        with open(DAILY_USAGE_FILE, "w") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass

def bump_api_calls(uid):
    p = load_profile(uid)
    if not p: return
    p["api_calls_total"] = p.get("api_calls_total", 0) + 1
    try:
        import os as _dco, json as _dcj
        from datetime import datetime as _dcdt
        _dc_path = "data/lifetime_stats.json"
        _dc = {}
        if _dco.path.exists(_dc_path):
            with open(_dc_path) as _dcf: _dc = _dcj.load(_dcf)
        _dc["total_calls"] = _dc.get("total_calls", 0) + 1
        _today = _dcdt.now().date().isoformat()
        _dc.setdefault("daily_calls", {})
        _dc["daily_calls"][_today] = _dc["daily_calls"].get(_today, 0) + 1
        with open(_dc_path, "w") as _dcf: _dcj.dump(_dc, _dcf, indent=2)
    except Exception as _dce:
        print(f"[daily-calls] {_dce}")
    save_profile(uid, p)
    # ---- daily counter ----
    today = datetime.now().strftime("%Y-%m-%d")
    daily = _load_daily()
    day = daily.setdefault(today, {"api_calls": 0, "users": []})
    day["api_calls"] = day.get("api_calls", 0) + 1
    uid_str = str(uid)
    if uid_str not in day.get("users", []):
        day.setdefault("users", []).append(uid_str)
    daily[today] = day
    _save_daily(daily)

def get_usage_stats(uid):
    p = load_profile(uid) or {}
    beh = p.get("behavior", {})
    return {
        "strikes_current": beh.get("strikes", 0),
        "strikes_total": p.get("strikes_total", 0),
        "blocks_total": p.get("blocks_total", 0),
        "api_calls_total": p.get("api_calls_total", 0),
        "blocked_until": beh.get("blocked_until"),
        "last_strike_at": p.get("last_strike_at"),
        "last_block_at": p.get("last_block_at"),
    }

def safe_send(chat_id, text, parse_mode=None, reply_markup=None):
    if not text:
        return
    while len(text) > TELEGRAM_MSG_LIMIT:
        cut = text.rfind("\n", 0, TELEGRAM_MSG_LIMIT)
        if cut == -1:
            cut = TELEGRAM_MSG_LIMIT
        try:
            bot.send_message(chat_id, text[:cut], parse_mode=parse_mode)
        except Exception:
            bot.send_message(chat_id, text[:cut])
        text = text[cut:].lstrip()
        time.sleep(0.3)
    if text:
        try:
            bot.send_message(chat_id, text, parse_mode=parse_mode,
                             reply_markup=reply_markup)
        except Exception:
            bot.send_message(chat_id, text, reply_markup=reply_markup)


def safe_edit(chat_id, message_id, text, parse_mode=None, reply_markup=None):
    try:
        if len(text) > TELEGRAM_MSG_LIMIT:
            bot.edit_message_text(chat_id=chat_id, message_id=message_id,
                                  text=text[:TELEGRAM_MSG_LIMIT],
                                  parse_mode=parse_mode)
            safe_send(chat_id, text[TELEGRAM_MSG_LIMIT:], parse_mode=parse_mode)
        else:
            bot.edit_message_text(chat_id=chat_id, message_id=message_id,
                                  text=text, parse_mode=parse_mode,
                                  reply_markup=reply_markup)
    except Exception:
        safe_send(chat_id, text, parse_mode=parse_mode, reply_markup=reply_markup)


def safe_send_photo(chat_id, photo_path, caption=None):
    try:
        with open(photo_path, "rb") as f:
            bot.send_photo(chat_id, f, caption=caption)
        return True
    except Exception:
        return False


# ==========================================================
# GATING
# ==========================================================
def _profile_ready(uid):
    p = load_profile(uid)
    if not p:
        return False, "no_profile"
    if not p.get("secured"):
        return False, "not_secured"
    # If user explicitly completed onboarding step, they are ready
    # (missing optional fields like exams/target_year can be set via /mode)
    if p.get("onboarding_step") == "done" and p.get("name"):
        return True, None
    if not p.get("name") or not p.get("institute") or not p.get("level"):
        return False, "not_onboarded"
    if not p.get("exams"):
        return False, "no_exams"
    if not p.get("target_year"):
        return False, "no_year"
    return True, None


def _send_setup_prompt(uid, reason):
    msgs = {
        "not_secured": "🔒 Please activate first. Send your key.",
        "not_onboarded": "⚠️ Finish your profile setup first.\n\nSend /start.",
        "no_exams": "⚠️ Complete your setup first.\n\nType /mode.",
        "no_year": "⚠️ Almost there.\n\nType /mode to set your target year.",
        "no_profile": "⚠️ Welcome!\n\nSend /start to begin.",
    }
    safe_send(uid, msgs.get(reason, "⚠️ Complete setup with /mode first."))


def _check_key_expired(uid, profile):
    if not profile.get("secured"):
        return False
    used_key = profile.get("activation_key")
    if not used_key:
        return False

    # 1. CHECK IF IT IS A TRIAL KEY
    if profile.get("is_trial"):
        import datetime as _dt
        try:
            exp = _dt.datetime.fromisoformat(profile.get("trial_expiry"))
            if _dt.datetime.now() > exp:
                safe_send(uid, "⏳ <b>Your 5-Day Free Trial has expired.</b>\n\nContact Admin to buy the original key:\n👉 <a href='https://wa.me/918074231426'>WhatsApp +91 80742 31426</a>", parse_mode="HTML")
                return True
        except: pass
        return False # Trial is valid and active!

    # 2. CHECK PAID KEYS
    current_keys = load_keys()
    if used_key not in current_keys:
        profile["secured"] = False
        profile["key_expired"] = True
        save_profile(uid, profile)
        safe_send(uid,
            "⌛ <b>Your activation key has expired.</b>\n\n"
            f"To get a fresh key, WhatsApp <a href='https://wa.me/918074231426'>Admin</a>.\n\n"
            "Send your new key here to unlock.",
            parse_mode="HTML")
        return True
    return False

def _days_until_exam(exam, year):
    if exam not in EXAM_MD:
        return None
    m, d = EXAM_MD[exam]
    try:
        exam_date = datetime(year, m, d).date()
    except Exception:
        return None
    today = datetime.now().date()
    return max(0, (exam_date - today).days)


def _countdown_footer(uid):
    p = load_profile(uid)
    if not p:
        return ""
    exams = p.get("exams", [])
    priority = p.get("priority")
    year = p.get("target_year")
    if not exams or not year:
        return ""
    ordered = []
    if priority and priority in exams:
        ordered.append(priority)
    for e in exams:
        if e not in ordered:
            ordered.append(e)
    lines = []
    for e in ordered:
        days = _days_until_exam(e, year)
        if days is None:
            continue
        name = EXAM_NAMES.get(e, e)
        if e == priority:
            lines.append(f"⏳ *{name} {year}: {days} days left* (primary)")
        else:
            lines.append(f"⏳ {name} {year}: {days} days left")
    if not lines:
        return ""
    return "\n\n━━━━━━━━━━━━━━━\n" + "\n".join(lines)


# ==========================================================
# PRICING / NO-KEY / STORY
# ==========================================================
def _pricing_message():
    return (
        "💰 <b>Pricing:</b>\n"
        "• <b>₹600</b> — 1 year access\n"
        "• <b>₹300</b> — 3 months access\n"
        "_Fixed for all exams._\n\n"
        "📞 To get your key, message admin Krishna Vamsi at Hemanth and Krishna Publications:\n"
        "WhatsApp: <a href='https://wa.me/918074231426'>+91 80742 31426</a>"
    )

def _no_key_message(short=False, uid=None):
    if short:
        return (
            "🔒 Hamilton needs an activation key.\n\n"
            "Send your key to begin, or contact <a href='https://wa.me/918074231426'>Admin</a>."
        )
    return (
        "🔒 <b>Hamilton needs an activation key to begin.</b>\n\n"
        + _pricing_message()
        + "\n\nOnce you receive your key, send it here to unlock Hamilton."
    )

def _hamilton_story():
    return (
        "🎬 *Why \"Hamilton\"?*\n\n"
        "Remember Cars 3? Lightning McQueen needed to beat Jackson Storm. "
        "He had three months. He had one shot.\n\n"
        "His trainer wasn't another racer. It was *Hamilton* — an AI that "
        "studied every lap, every turn, every mistake, and quietly guided "
        "Lightning back to the top.\n\n"
        "Just like that, Hamilton was built to do one thing:\n"
        "*Stand beside you for these final months and pull you to your rank.*\n\n"
        "Three months. One shot. Let's make it count.\n\n"
        "— Hamilton Study AI\n"
        "   by Hemanth and Krishna Publications"
    )


# ==========================================================
# UTILITY
# ==========================================================
def _bump_retry(uid):
    _QGEN_RETRIES[uid] = _QGEN_RETRIES.get(uid, 0) + 1
    return _QGEN_RETRIES[uid]


def _reset_retry(uid):
    _QGEN_RETRIES[uid] = 0


def difficulty_str(d):
    if not isinstance(d, str):
        return str(d)
    return {"easy": "Easy", "medium": "Medium", "hard": "Hard"}.get(d, d.capitalize())


def _is_guess(q, time_taken):
    if q.get("logic_type") != "calc":
        return False
    return time_taken < q.get("min_realistic_sec", 20)


print("bot.py Chunk 1 loaded: foundation ready.")


# ==========================================================
# c01 - Sticker helper (Stage 1, flag-gated)
# ==========================================================
def try_send_sticker(chat_id, event_key):
    """Safe sticker sender. Never raises. Type-only logging."""
    try:
        if not getattr(config, "ENABLE_STICKERS", False):
            return
        sticker_id = getattr(config, "STICKER_IDS", {}).get(event_key)
        if not sticker_id:
            return
        bot.send_sticker(chat_id=chat_id, sticker=sticker_id)
    except Exception as e:
        try:
            print(f"[stickers] fail '{event_key}': {type(e).__name__}")
        except Exception:
            pass


# ==========================================================
# MASTER /help COMMAND (Registered before text handlers)
# ==========================================================
@bot.message_handler(commands=['help'])
def cmd_help_master(message):
    uid = message.chat.id
    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    kb = InlineKeyboardMarkup(row_width=2)
    kb.row(
        InlineKeyboardButton("📚 Study", callback_data="help_cat:study"),
        InlineKeyboardButton("🧪 Test & Practice", callback_data="help_cat:test")
    )
    kb.row(
        InlineKeyboardButton("📊 Profile & Stats", callback_data="help_cat:profile"),
        InlineKeyboardButton("⚙️ System", callback_data="help_cat:system")
    )
    kb.add(InlineKeyboardButton("❌ Close Help", callback_data="help_close"))
    safe_send(uid, "🤖 *Hamilton Help Menu*\n\nTap a category below:", parse_mode="Markdown", reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith("help_cat:"))
def cb_help_cat_master(call):
    cat = call.data.split(":")[1]
    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    kb = InlineKeyboardMarkup(row_width=2)
    
    if cat == "study":
        kb.row(InlineKeyboardButton("/mode", callback_data="help_cmd:mode"), InlineKeyboardButton("/select", callback_data="help_cmd:select"))
        kb.row(InlineKeyboardButton("/notes", callback_data="help_cmd:notes"), InlineKeyboardButton("/plan", callback_data="help_cmd:plan"))
        text = "📚 *Study Commands*\n\nTap a command to learn what it does."
    elif cat == "test":
        kb.row(InlineKeyboardButton("/exam", callback_data="help_cmd:exam"), InlineKeyboardButton("/pyq", callback_data="help_cmd:pyq"))
        kb.row(InlineKeyboardButton("/stop", callback_data="help_cmd:stop"), InlineKeyboardButton("/bookmarks", callback_data="help_cmd:bookmarks"))
        text = "🧪 *Test & Practice Commands*\n\nTap a command to learn what it does."
    elif cat == "profile":
        kb.row(InlineKeyboardButton("/status", callback_data="help_cmd:status"), InlineKeyboardButton("/health", callback_data="help_cmd:health"))
        kb.row(InlineKeyboardButton("/leaderboard", callback_data="help_cmd:leaderboard"), InlineKeyboardButton("/find", callback_data="help_cmd:find"))
        text = "📊 *Profile & Stats*\n\nTap a command to learn what it does."
    elif cat == "system":
        kb.row(InlineKeyboardButton("/start", callback_data="help_cmd:start"), InlineKeyboardButton("/cancel", callback_data="help_cmd:cancel"))
        kb.row(InlineKeyboardButton("/clear_data", callback_data="help_cmd:clear_data"))
        text = "⚙️ *System Commands*\n\nTap a command to learn what it does."
        
    kb.add(InlineKeyboardButton("🔙 Back to Categories", callback_data="help_back_master"))
    try: bot.edit_message_text(text, chat_id=call.from_user.id, message_id=call.message.message_id, reply_markup=kb, parse_mode="Markdown")
    except: pass
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data.startswith("help_cmd:"))
def cb_help_cmd_master(call):
    cmd = call.data.split(":")[1]
    from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
    kb = InlineKeyboardMarkup(row_width=1)
    descriptions = {
        "start": "🚀 *Start*\nInitializes your Hamilton journey.",
        "mode": "📚 *Mode*\nSet up your exams, priority exam, target year, and target marks.",
        "select": "🎯 *Select*\nPick the specific chapters you want to focus on.",
        "exam": "🧪 *Exam*\nEnter Practice, Test, Conceptual, or PYQ mode.",
        "pyq": "📝 *PYQ*\nPractice REAL questions from past JEE/EAMCET papers.",
        "notes": "📖 *Notes*\nGenerates structured short notes as a PDF.",
        "plan": "📅 *Plan*\nGenerates a study schedule.",
        "status": "👤 *Status*\nShows your profile summary.",
        "health": "❤️ *Health*\nShows your readiness across all three subjects.",
        "leaderboard": "🏆 *Leaderboard*\nShows top performers.",
        "find": "🔍 *Find*\nSearch for a user by HKU ID.",
        "bookmarks": "🔖 *Bookmarks*\nView saved questions.",
        "stop": "🛑 *Stop*\nEnds your current session.",
        "clear_data": "⚠️ *Clear Data*\nDeletes your profile.",
        "cancel": "✖️ *Cancel*\nAborts any active setup."
    }
    try: bot.edit_message_text(descriptions.get(cmd, "No description."), chat_id=call.from_user.id, message_id=call.message.message_id, reply_markup=kb, parse_mode="Markdown")
    except: pass
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data == "help_back_master")
def cb_help_back_master(call):
    cmd_help_master(call.message)
    bot.answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data == "help_close")
def cb_help_close_master(call):
    try: bot.delete_message(call.from_user.id, call.message.message_id)
    except: pass
    bot.answer_callback_query(call.id, "Closed")



def cb_sub_mode_master(call):
    uid = call.from_user.id
    mode = call.data.split(":")[1]
    import bot_chunks.c06 as c06_mod
    if hasattr(c06_mod, "_start_exam_setup"):
        c06_mod._start_exam_setup(uid, call.message.message_id, mode)
    bot.answer_callback_query(call.id)











# ==========================================================
# THE FINAL ULTIMATE EXAM ENGINE
# ==========================================================
import json
import time
import threading
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton

globals()['bot']._exam_state = getattr(bot, "_exam_state", {})

# DISABLED_OVERRIDE: # DISABLED_OVERRIDE: # DISABLED_OLD
def cmd_exam_final(message):
    uid = message.chat.id
    globals()['bot']._exam_state[uid] = {}
    kb = InlineKeyboardMarkup(row_width=2)
    kb.add(
        InlineKeyboardButton("📖 Practice", callback_data="ex_main:practice"),
        InlineKeyboardButton("📝 Test", callback_data="ex_main:test")
    )
    kb.add(
        InlineKeyboardButton("💡 Concept Mastery", callback_data="ex_main:conceptual"),
        InlineKeyboardButton("🔍 PYQ Explorer", callback_data="ex_main:pyq")
    )
    safe_send(uid, "🎓 *Hamilton Exam Center*\n\nSelect a section:", parse_mode="Markdown", reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith("ex_main:"))
def cb_ex_main(call):
    uid = call.from_user.id
    mode = call.data.split(":")[1]
    globals()['bot']._exam_state[uid]["mode"] = mode
    
    if mode == "conceptual":
        kb = InlineKeyboardMarkup(row_width=1)
        kb.add(
            InlineKeyboardButton("🧠 Pure Conceptual", callback_data="ex_sub_mode:conceptual"),
            InlineKeyboardButton("⚠️ Exceptional Case", callback_data="ex_sub_mode:exceptional"),
            InlineKeyboardButton("🔙 Back to Menu", callback_data="ex_back_menu")
        )
        try: globals()['bot'].edit_message_text("💡 *Conceptual Mastery*\n\nSelect type:", chat_id=uid, message_id=call.message.message_id, reply_markup=kb, parse_mode="Markdown")
        except: pass
        globals()['bot'].answer_callback_query(call.id)
        return
        
    _ex_ask_exam(uid, call.message.message_id)
    globals()['bot'].answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data.startswith("ex_sub_mode:"))
def cb_ex_sub_mode(call):
    uid = call.from_user.id
    globals()['bot']._exam_state[uid]["mode"] = call.data.split(":")[1]
    _ex_ask_exam(uid, call.message.message_id)
    globals()['bot'].answer_callback_query(call.id)

def _ex_ask_exam(uid, msg_id):
    kb = InlineKeyboardMarkup(row_width=1)
    kb.add(
        InlineKeyboardButton("🎓 JEE Advanced", callback_data="ex_exam:JEE_ADV"),
        InlineKeyboardButton("📝 JEE Mains", callback_data="ex_exam:JEE_MAIN"),
        InlineKeyboardButton("📝 AP EAMCET", callback_data="ex_exam:EAMCET"),
        InlineKeyboardButton("🔙 Back", callback_data="ex_back_menu")
    )
    try: globals()['bot'].edit_message_text("Select Exam:", chat_id=uid, message_id=msg_id, reply_markup=kb)
    except: pass

@bot.callback_query_handler(func=lambda c: c.data.startswith("ex_exam:"))
def cb_ex_exam(call):
    uid = call.from_user.id
    exam = call.data.split(":")[1]
    globals()['bot']._exam_state[uid]["exam"] = exam
    
    if exam == "JEE_ADV" and globals()['bot']._exam_state[uid]["mode"] == "test":
        kb = InlineKeyboardMarkup(row_width=2)
        kb.add(
            InlineKeyboardButton("📄 Paper 1 (3h)", callback_data="ex_paper:1"),
            InlineKeyboardButton("📄 Paper 2 (3h)", callback_data="ex_paper:2"),
            InlineKeyboardButton("📚 Both (6h)", callback_data="ex_paper:both")
        )
        kb.add(InlineKeyboardButton("🔙 Back", callback_data="ex_back_menu"))
        try: globals()['bot'].edit_message_text("Select Paper(s):", chat_id=uid, message_id=call.message.message_id, reply_markup=kb)
        except: pass
    else:
        _ex_ask_subjects(uid, call.message.message_id)
    globals()['bot'].answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data.startswith("ex_paper:"))
def cb_ex_paper(call):
    uid = call.from_user.id
    globals()['bot']._exam_state[uid]["paper"] = call.data.split(":")[1]
    _ex_ask_subjects(uid, call.message.message_id)
    globals()['bot'].answer_callback_query(call.id)

def _ex_ask_subjects(uid, msg_id):
    globals()['bot']._exam_state[uid]["subjects"] = set()
    kb = InlineKeyboardMarkup(row_width=3)
    kb.row(
        InlineKeyboardButton("Maths", callback_data="old_ex_subj:Maths"),
        InlineKeyboardButton("Physics", callback_data="old_ex_subj:Physics"),
        InlineKeyboardButton("Chemistry", callback_data="old_ex_subj:Chemistry")
    )
    kb.row(InlineKeyboardButton("▶️ Continue", callback_data="ex_subj_cont"), InlineKeyboardButton("✖️ Clear", callback_data="ex_subj_clear"))
    kb.row(InlineKeyboardButton("🔙 Back", callback_data="ex_back_menu"))
    try: globals()['bot'].edit_message_text("Select Subjects:", chat_id=uid, message_id=msg_id, reply_markup=kb)
    except: pass

@bot.callback_query_handler(func=lambda c: c.data.startswith("ex_subj:"))
def cb_ex_subj(call):
    uid = call.from_user.id
    subj = call.data.split(":")[1]
    mode = globals()['bot']._exam_state[uid].get("mode")
    subs = globals()['bot']._exam_state[uid].get("subjects", set())
    
    if mode != "test":
        if subj in subs:
            subs.remove(subj)
        else:
            subs.clear()
            subs.add(subj)
    else:
        if subj in subs: subs.remove(subj)
        else: subs.add(subj)
        
    globals()['bot']._exam_state[uid]["subjects"] = subs
    
    kb = InlineKeyboardMarkup(row_width=3)
    m = "✅ Maths" if "Maths" in subs else "Maths"
    p = "✅ Physics" if "Physics" in subs else "Physics"
    c = "✅ Chemistry" if "Chemistry" in subs else "Chemistry"
    kb.row(InlineKeyboardButton(m, callback_data="old_ex_subj:Maths"), InlineKeyboardButton(p, callback_data="old_ex_subj:Physics"), InlineKeyboardButton(c, callback_data="old_ex_subj:Chemistry"))
    kb.row(InlineKeyboardButton("▶️ Continue", callback_data="ex_subj_cont"), InlineKeyboardButton("✖️ Clear", callback_data="ex_subj_clear"))
    kb.row(InlineKeyboardButton("🔙 Back", callback_data="ex_back_menu"))
    try: bot.edit_message_reply_markup(uid, call.message.message_id, reply_markup=kb)
    except: pass
    globals()['bot'].answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data == "ex_subj_cont")
def cb_ex_subj_cont(call):
    uid = call.from_user.id
    subs = list(globals()['bot']._exam_state[uid].get("subjects", set()))
    if not subs:
        globals()['bot'].answer_callback_query(call.id, "Select at least one subject!")
        return
        
    mode = globals()['bot']._exam_state[uid].get("mode")
    if mode in ("conceptual", "exceptional"):
        globals()['bot']._exam_state[uid]["awaiting_count"] = True
        globals()['bot'].edit_message_text("🔢 *How many questions?*\n\nSend a number from 1 to 80:", chat_id=uid, message_id=call.message.message_id, parse_mode="Markdown")
    else:
        globals()['bot']._exam_state[uid]["chap_idx"] = 0
        globals()['bot']._exam_state[uid]["chap_page"] = 0
        _ex_ask_chapters(uid, subs[0], call.message.message_id)
    globals()['bot'].answer_callback_query(call.id)

@bot.message_handler(func=lambda m: getattr(bot, "_exam_state", {}).get(m.chat.id, {}).get("awaiting_count") == True, content_types=['text'])
def cb_ex_capture_count(message):
    uid = message.chat.id
    try:
        count = int(message.text.strip())
        if count < 1 or count > 80: raise ValueError
    except:
        safe_send(uid, "❌ Invalid. Enter 1-80:")
        return
    globals()['bot']._exam_state[uid]["awaiting_count"] = False
    globals()['bot']._exam_state[uid]["max_q"] = count
    subs = list(globals()['bot']._exam_state[uid].get("subjects", set()))
    globals()['bot']._exam_state[uid]["chap_idx"] = 0
    globals()['bot']._exam_state[uid]["chap_page"] = 0
    _ex_ask_chapters(uid, subs[0], None)

def _ex_ask_chapters(uid, subject, msg_id):
    exam = globals()['bot']._exam_state[uid]["exam"]
    mode = globals()['bot']._exam_state[uid].get("mode", "practice")
    
    if globals()['bot']._exam_state[uid].get("current_subject") != subject:
        globals()['bot']._exam_state[uid]["chap_page"] = 0
        
    globals()['bot']._exam_state[uid]["current_subject"] = subject
    globals()['bot']._exam_state[uid].setdefault("selected_chapters", {})
    
    _map = {"JEE_ADV": "jee_adv", "JEE_MAIN": "jee_main", "EAMCET": "eamcet"}
    prefix = _map.get(exam, "jee_main")
    fn = f"data/{prefix}_{subject.lower() if subject.lower() != 'maths' else 'maths'}.json"
    
    chapters = []
    try:
        with open(fn, "r") as f:
            chapters = list(json.load(f).keys())
    except: pass
        
    page = globals()['bot']._exam_state[uid].get("chap_page", 0)
    per_page = 6
    start = page * per_page
    end = start + per_page
    
    kb = InlineKeyboardMarkup(row_width=2)
    btns = []
    selected = globals()['bot']._exam_state[uid]["selected_chapters"].get(subject, set())
    
    for i, ch in enumerate(chapters[start:end]):
        num = start + i + 1
        mark = "✅ " if ch in selected else ""
        btns.append(InlineKeyboardButton(f"{mark}{num}. {ch[:15]}", callback_data=f"ex_ch:{ch}"))
        
    if len(btns) % 2 != 0:
        btns.append(InlineKeyboardButton(" ", callback_data="ex_noop"))
    for i in range(0, len(btns), 2):
        kb.row(btns[i], btns[i+1])
        
    nav = []
    if page > 0: nav.append(InlineKeyboardButton("⬅️ Prev", callback_data="ex_chpage:-1"))
    if end < len(chapters): nav.append(InlineKeyboardButton("Next ➡️", callback_data="ex_chpage:1"))
    if nav: kb.row(*nav)
    
    kb.row(
        InlineKeyboardButton("▶️ Continue", callback_data="ex_chcont"),
        InlineKeyboardButton("✖️ Clear", callback_data="ex_chclear")
    )
    kb.row(InlineKeyboardButton("🔙 Back", callback_data="ex_back_menu"))
    
    rule_str = "Select ONE chapter" if mode != "test" else "Select any chapters"
    text = f"📚 *{subject}* - Select Chapters ({rule_str}):\n(Selected: {len(selected)})"
    if msg_id:
        try: globals()['bot'].edit_message_text(text, chat_id=uid, message_id=msg_id, reply_markup=kb, parse_mode="Markdown")
        except: pass
    else:
        safe_send(uid, text, parse_mode="Markdown", reply_markup=kb)

@bot.callback_query_handler(func=lambda c: c.data.startswith("ex_ch:"))
def cb_ex_ch(call):
    uid = call.from_user.id
    ch = call.data.split(":", 1)[1]
    subj = globals()['bot']._exam_state[uid]["current_subject"]
    mode = globals()['bot']._exam_state[uid].get("mode", "practice")
    sel = globals()['bot']._exam_state[uid]["selected_chapters"].setdefault(subj, set())
    
    if ch in sel: 
        sel.remove(ch)
    else: 
        if mode != "test": sel.clear()
        sel.add(ch)
        
    _ex_ask_chapters(uid, subj, call.message.message_id)
    globals()['bot'].answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data.startswith("ex_chpage:"))
def cb_ex_chpage(call):
    uid = call.from_user.id
    delta = int(call.data.split(":")[1])
    globals()['bot']._exam_state[uid]["chap_page"] += delta
    _ex_ask_chapters(uid, globals()['bot']._exam_state[uid]["current_subject"], call.message.message_id)
    globals()['bot'].answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data == "ex_chclear")
def cb_ex_chclear(call):
    uid = call.from_user.id
    subj = globals()['bot']._exam_state[uid]["current_subject"]
    globals()['bot']._exam_state[uid]["selected_chapters"][subj] = set()
    _ex_ask_chapters(uid, subj, call.message.message_id)
    globals()['bot'].answer_callback_query(call.id)

@bot.callback_query_handler(func=lambda c: c.data == "ex_chcont")
def cb_ex_chcont(call):
    uid = call.from_user.id
    subj = globals()['bot']._exam_state[uid]["current_subject"]
    subs = list(globals()['bot']._exam_state[uid]["subjects"])
    
    sel = globals()['bot']._exam_state[uid]["selected_chapters"].get(subj, set())
    if not sel:
        globals()['bot'].answer_callback_query(call.id, "Select at least one chapter!")
        return
        
    idx = globals()['bot']._exam_state[uid].get("chap_idx", 0)
    if idx + 1 < len(subs):
        globals()['bot']._exam_state[uid]["chap_idx"] += 1
        globals()['bot']._exam_state[uid]["chap_page"] = 0
        _ex_ask_chapters(uid, subs[idx+1], call.message.message_id)
    else:
        _ex_ask_level(uid, call.message.message_id)
    globals()['bot'].answer_callback_query(call.id)

def _ex_ask_level(uid, msg_id):
    kb = InlineKeyboardMarkup(row_width=3)
    kb.row(
        InlineKeyboardButton("L1 (Mains)", callback_data="old_ex_lvl:1"),
        InlineKeyboardButton("L2 (Adv)", callback_data="old_ex_lvl:2"),
        InlineKeyboardButton("L3 (Death)", callback_data="old_ex_lvl:3")
    )
    kb.row(InlineKeyboardButton("🔙 Back", callback_data="ex_back_menu"))
    try: globals()['bot'].edit_message_text("Select Difficulty Level:", chat_id=uid, message_id=msg_id, reply_markup=kb)
    except: pass

@bot.callback_query_handler(func=lambda c: c.data.startswith("ex_lvl:"))
def cb_ex_lvl(call):
    uid = call.from_user.id
    lvl = int(call.data.split(":")[1])
    state = globals()['bot']._exam_state[uid]
    state["level"] = lvl
    try: globals()['bot'].delete_message(uid, call.message.message_id)
    except: pass
    
    mode = state.get("mode", "practice")
    
    # 5-4-3-2-1 Countdown
    msg = safe_send(uid, "⏳ *Preparing test...* 5", parse_mode="Markdown")
    for i in range(4, 0, -1):
        time.sleep(1)
        try: globals()['bot'].edit_message_text(f"⏳ *Preparing test...* {i}", chat_id=uid, message_id=msg.message_id, parse_mode="Markdown")
        except: pass
    time.sleep(1)
    try: globals()['bot'].delete_message(uid, msg.message_id)
    except: pass
    
    if mode in ("practice", "conceptual", "exceptional"):
        _ex_start_practice(uid)
    else:
        _ex_start_test(uid)

def _ex_start_practice(uid):
    state = globals()['bot']._exam_state[uid]
    exam = state["exam"]
    subs = list(state["subjects"])
    mode = state.get("mode", "practice")
    
    chapters_str = "\n".join([f"• {s}: {len(c)} selected" for s, c in state["selected_chapters"].items()])
    intro = f"🚀 *{mode.upper()} STARTED!*\n\n"
    intro += f"📚 *Subjects:*\n{chapters_str}\n\n"
    intro += f"📝 *Rules:*\n- Solutions will appear instantly\n- No timer limit\n\n"
    intro += f"_Generating Q1..._"
    loader = safe_send(uid, intro, parse_mode="Markdown")
    
    # Prepare session
    sess = exam_engine.get_session(uid)
    if not sess: sess = exam_engine.new_practice_session(uid, exam=exam)
    sess["mode"] = mode
    sess["exam"] = exam
    sess["subject"] = subs[0]
    sess["level"] = state["level"]
    sess["max_q"] = state.get("max_q", 999)
    sess["show_solution"] = True
    
    # DIRECT, SYNCHRONOUS GENERATION
    try:
        import sys
        _b = bot
        
        p = load_profile(uid)
        subj = subs[0]
        ch = list(state["selected_chapters"].get(subj, []))[0]
        
        # We grab the first subtopic from the JSON to guarantee it works
        import json
        with open(f"data/jee_adv_{subj.lower()}.json") as f:
            data = json.load(f)
        sub = list(data[ch].keys())[0]
        
        q = exam_engine.generate_question(exam, subj, ch, sub, q_type="mcq", difficulty="easy")
        
        if q:
            q["_meta"] = {"subject": subj, "chapter": ch, "subtopic": sub}
            import bot_chunks.c06 as c06_mod
            c06_mod.PRELOAD_QUEUE[uid] = [q]
            
            try: _b.delete_message(uid, loader.message_id)
            except: pass
            c06_mod._send_next_test_q(uid)
        else:
            try: _b.edit_message_text("⚠️ AI returned None. Check API keys.", chat_id=uid, message_id=loader.message_id)
            except: pass
            
    except Exception as e:
        try: 
            import sys
            _b = bot
            _b.edit_message_text(f"⚠️ Error: {e}", chat_id=uid, message_id=loader.message_id)
        except: pass

def _ex_start_test(uid):
    state = globals()['bot']._exam_state[uid]
    exam = state["exam"]
    subs = list(state["subjects"])
    papers = state.get("paper", "1")
    
    mins = (60 if exam == "JEE_MAIN" else 45) * len(subs)
    if papers == "both": mins *= 2
    
    chapters_str = "\n".join([f"• {s}: {len(c)} selected" for s, c in state["selected_chapters"].items()])
    intro = f"🚀 *TEST STARTED!*\n\n"
    intro += f"📚 *Sections:*\n{chapters_str}\n\n"
    intro += f"⏱️ *Time:* {mins} minutes\n"
    intro += f"📝 *Rules:*\n- Strict timer\n- No feedback until end\n\n"
    intro += f"_Generating Q1..._"
    loader = safe_send(uid, intro, parse_mode="Markdown")
    
    sess = exam_engine.get_session(uid)
    if not sess: sess = exam_engine.new_test_session(uid, exam, subs, {}, papers=1)
    sess["mode"] = "test"
    sess["exam"] = exam
    sess["subjects"] = subs
    sess["level"] = state["level"]
    sess["show_solution"] = False
    
    try:
        import sys
        _b = bot
        
        subj = subs[0]
        ch = list(state["selected_chapters"].get(subj, []))[0]
        
        import json
        with open(f"data/jee_adv_{subj.lower()}.json") as f:
            data = json.load(f)
        sub = list(data[ch].keys())[0]
        
        q = exam_engine.generate_question(exam, subj, ch, sub, q_type="mcq", difficulty="easy")
        
        if q:
            q["_meta"] = {"subject": subj, "chapter": ch, "subtopic": sub}
            import bot_chunks.c06 as c06_mod
            c06_mod.PRELOAD_QUEUE[uid] = [q]
            
            timer_manager.start_test_timer(globals()['bot'], uid, mins, on_time_up=c06_mod._test_paper_time_up)
            
            try: _b.delete_message(uid, loader.message_id)
            except: pass
            c06_mod._send_next_test_q(uid)
        else:
            try: _b.edit_message_text("⚠️ AI returned None. Check API keys.", chat_id=uid, message_id=loader.message_id)
            except: pass
            
    except Exception as e:
        try: 
            import sys
            _b = bot
            _b.edit_message_text(f"⚠️ Error: {e}", chat_id=uid, message_id=loader.message_id)
        except: pass

def cb_ex_back_menu(call):
    cmd_exam_final(call.message)
    globals()['bot'].answer_callback_query(call.id)


try:
    if not hasattr(bot, '_test_multi_state'):
        bot._test_multi_state = {}
except Exception:
    pass
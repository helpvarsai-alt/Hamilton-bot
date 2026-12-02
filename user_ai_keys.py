"""Per-user Gemini API keys (bring your own key).

Each user pastes their own free Google AI Studio key during onboarding (or
later with /apikey). The key is stored in that user's profile and is used only
for that user's AI requests -- never shared with other users.
"""

import json
import os
import threading
import time

try:
    import config
    _PROFILE_DIR = getattr(config, "PROFILE_DIR", "profiles")
except Exception:  # pragma: no cover
    _PROFILE_DIR = "profiles"

_CACHE = {}
_LOCK = threading.Lock()
_CACHE_TTL = 30  # seconds


def _path(uid):
    return os.path.join(_PROFILE_DIR, "%s.json" % uid)


def get_key(uid):
    """Return the user's Gemini key, or "" when they have not added one."""
    if uid is None:
        return ""
    now = time.time()
    with _LOCK:
        hit = _CACHE.get(str(uid))
        if hit and (now - hit[0]) < _CACHE_TTL:
            return hit[1]
    key = ""
    try:
        with open(_path(uid), encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            key = str(data.get("gemini_key") or "").strip()
    except (FileNotFoundError, ValueError, OSError):
        key = ""
    with _LOCK:
        _CACHE[str(uid)] = (now, key)
    return key


def clear_cache(uid=None):
    with _LOCK:
        if uid is None:
            _CACHE.clear()
        else:
            _CACHE.pop(str(uid), None)


def validate_key(key, timeout=20):
    """Ask Google whether the pasted key exists. Returns (ok, reason)."""
    import requests

    key = (key or "").strip()
    if len(key) < 20:
        return False, "too short"
    try:
        r = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            params={"key": key},
            timeout=timeout,
        )
    except Exception as e:
        return False, "network error (%s)" % type(e).__name__
    if r.status_code == 200:
        return True, "ok"
    if r.status_code in (400, 401, 403):
        return False, "Google says this key is not valid"
    if r.status_code == 429:
        return True, "ok (quota limited)"
    return False, "Google replied %s" % r.status_code


def key_stats():
    """(profiles, profiles with a key) for the admin status page."""
    total = 0
    with_key = 0
    try:
        names = os.listdir(_PROFILE_DIR)
    except OSError:
        return 0, 0
    for name in names:
        if not name.endswith(".json"):
            continue
        total += 1
        try:
            with open(os.path.join(_PROFILE_DIR, name), encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and str(data.get("gemini_key") or "").strip():
                with_key += 1
        except Exception:
            pass
    return total, with_key

"""Durable user-data storage for hosts with an ephemeral disk (Render).

Render deletes the container filesystem on every deploy and restart, which used
to wipe every profile. This module mirrors the small, user-owned files under
profiles/, bookmarks/ and data/ to a free Turso (SQLite) database over plain
HTTPS, and restores them at boot before any handler runs.

Set TURSO_URL (https://<db>-<org>.turso.io) and TURSO_TOKEN in the environment.
Without them the bot runs exactly as before and logs a warning.
"""

import json
import os
import threading
import time

TABLE = "hk_files"
ROOT_DIRS = ("profiles", "bookmarks", "data")

# Never mirrored: large static content and transient locks.
SKIP_DIRS = ("data/extracted_books_v3", "data/pyq_images", "svg_temp")
SKIP_SUFFIXES = (".lock", ".png", ".jpg", ".jpeg", ".pdf", ".tmp", ".pyc")
SKIP_NAMES = {"data/pyq_master.json", "data/books_master.json",
              "data/agent_status.json"}
MAX_BYTES = 400_000          # a single user file is never this big
SYNC_INTERVAL = 6            # seconds between scans
HTTP_TIMEOUT = 8

_started = False
_start_lock = threading.Lock()


def _env(name):
    return (os.environ.get(name) or "").strip()


def enabled():
    return bool(_env("TURSO_URL") and _env("TURSO_TOKEN"))


def _endpoint():
    url = _env("TURSO_URL").rstrip("/")
    if url.startswith("libsql://"):
        url = "https://" + url[len("libsql://"):]
    if not url.startswith("http"):
        url = "https://" + url
    if not url.endswith("/v2/pipeline"):
        url += "/v2/pipeline"
    return url


def _pipeline(statements, timeout=HTTP_TIMEOUT):
    """Run [(sql, args), ...] in one request. Returns the results list or None."""
    import requests

    requests_body = []
    for sql, args in statements:
        stmt = {"sql": sql}
        if args:
            stmt["args"] = args
        requests_body.append({"type": "execute", "stmt": stmt})
    requests_body.append({"type": "close"})
    try:
        r = requests.post(
            _endpoint(),
            headers={"Authorization": "Bearer " + _env("TURSO_TOKEN"),
                     "Content-Type": "application/json"},
            data=json.dumps({"requests": requests_body}),
            timeout=timeout,
        )
    except Exception as e:
        print("[durable] network error: %s" % type(e).__name__)
        return None
    if r.status_code != 200:
        print("[durable] HTTP %s: %s" % (r.status_code, r.text[:160]))
        return None
    try:
        payload = r.json()
    except Exception:
        print("[durable] bad JSON from Turso")
        return None
    results = payload.get("results") or []
    for item in results:
        if item.get("type") == "error":
            print("[durable] SQL error: %s" % str(item)[:160])
            return None
    return results


def _rows(results):
    """Flatten the first execute result into python values."""
    out = []
    if not results:
        return out
    try:
        rows = results[0]["response"]["result"]["rows"]
    except Exception:
        return out
    for row in rows:
        out.append([c.get("value") for c in row])
    return out


_table_state = {"ready": False}


def _table_ready():
    return _table_state["ready"]


def _ensure_table():
    if _table_state["ready"]:
        return True
    ok = _pipeline([(
        "CREATE TABLE IF NOT EXISTS %s ("
        "path TEXT PRIMARY KEY, body TEXT NOT NULL, updated_at TEXT NOT NULL)"
        % TABLE, None)]) is not None
    if ok:
        _table_state["ready"] = True
    return ok


def _write_file(path, body):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".cloudtmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(body)
    os.replace(tmp, path)


def restore():
    """Pull every stored file that is missing locally. Returns how many."""
    if not _ensure_table():
        return 0
    results = _pipeline([(
        "SELECT path, body FROM %s ORDER BY updated_at DESC LIMIT 2000" % TABLE,
        None)])
    restored = 0
    for row in _rows(results):
        if len(row) < 2:
            continue
        rel, body = row[0], row[1]
        if not rel or body is None:
            continue
        if not _managed_path(rel):
            continue
        try:
            if os.path.exists(rel):
                continue        # local (newer) copy wins
            _write_file(rel, body)
            restored += 1
            _managed.add(rel)
            try:
                st = os.stat(rel)
                _sig[rel] = (st.st_mtime_ns, st.st_size)
            except OSError:
                pass
        except Exception as e:
            print("[durable] restore %s failed: %s" % (rel, e))
    return restored


_managed = set()
_sig = {}


def _managed_path(rel):
    rel = rel.replace("\\", "/")
    if rel in SKIP_NAMES:
        return False
    if any(rel.startswith(d + "/") for d in SKIP_DIRS):
        return False
    if rel.endswith(SKIP_SUFFIXES):
        return False
    return rel.split("/")[0] in ROOT_DIRS


def _scan():
    found = {}
    for root in ROOT_DIRS:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for name in filenames:
                rel = os.path.join(dirpath, name).replace("\\", "/")
                if not _managed_path(rel):
                    continue
                try:
                    st = os.stat(rel)
                except OSError:
                    continue
                if st.st_size > MAX_BYTES:
                    continue
                found[rel] = (st.st_mtime_ns, st.st_size)
    return found


def sync_once():
    """Upload changed files, delete rows for files removed locally."""
    if not enabled():
        return
    current = _scan()
    if not _table_ready():
        if not _ensure_table():
            return
    upserts = []
    for rel, sig in current.items():
        if _sig.get(rel) == sig:
            continue
        try:
            with open(rel, encoding="utf-8") as fh:
                body = fh.read()
        except (OSError, UnicodeDecodeError):
            continue
        upserts.append((
            "INSERT INTO %s (path, body, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(path) DO UPDATE SET body=excluded.body, "
            "updated_at=excluded.updated_at" % TABLE,
            [{"type": "text", "value": rel},
             {"type": "text", "value": body},
             {"type": "text", "value": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}]))
        _sig[rel] = sig
        _managed.add(rel)

    gone = [p for p in _managed if p not in current]

    for start in range(0, len(upserts), 40):
        if not _pipeline(upserts[start:start + 40]):
            return

    deletes = []
    for rel in gone:
        deletes.append(("DELETE FROM %s WHERE path = ?" % TABLE,
                        [{"type": "text", "value": rel}]))
    for start in range(0, len(deletes), 40):
        if not _pipeline(deletes[start:start + 40]):
            return
    for rel in gone:
        _managed.discard(rel)
        _sig.pop(rel, None)


def _loop():
    _last_error = 0.0
    while True:
        try:
            sync_once()
        except Exception as e:
            now = time.time()
            if now - _last_error > 60:
                _last_error = now
                print("[durable] sync failed: %s" % e)
        time.sleep(SYNC_INTERVAL)


def start_sync():
    global _started
    with _start_lock:
        if _started or not enabled():
            return
        _started = True
    t = threading.Thread(target=_loop, name="durable-sync", daemon=True)
    t.start()


def boot():
    """Restore user data, then keep it mirrored. Safe to call more than once."""
    if not enabled():
        print("⚠️ TURSO_URL/TURSO_TOKEN not set — user data will NOT survive a "
              "Render redeploy. See .env.example.")
        return
    restored = restore()
    if restored:
        print("☁️ durable store: restored %d user files" % restored)
    else:
        print("☁️ durable store: connected (nothing to restore)")
    start_sync()

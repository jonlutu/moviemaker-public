"""approval.py — 6-digit approval codes for anything that spends money.

Pattern:
  * create() makes a random 6-digit code, sends it to the user through the notification bot
    Telegram bot together with what it would pay for, and stores only a salted hash.
  * verify() accepts the code once, within 15 minutes; 3 wrong tries void it.
  * If the message cannot be sent, nothing is stored and nothing can be spent.

The payload saved with a code is the exact batch it approves (shots, engine, options, estimate),
so a code can never start a different batch than the one described in the message.

Test hook (OFF unless the environment variable MM_TEST_APPROVAL=1 is set for a test process -
never set it in the service unit): create() also returns the code as "test_code", every message
starts with "TEST from Movie Maker build", and real messages are only sent while the counter
in data/test_notify.json is below MM_TEST_NOTIFY_MAX (default 0 = send none).
"""
import hashlib
import hmac
import os
import secrets
import threading
import time
import urllib.parse
import urllib.request

import config
from lib import store

_lock = threading.Lock()


def _path():
    return store.data_path("approvals.json")


def _load():
    d = store.read_json(_path(), {})
    d = d if isinstance(d, dict) else {}
    return {k: v for k, v in d.items() if isinstance(v, dict) and v.get("expires", 0) > time.time()}


def _hash(salt, code):
    return hashlib.sha256((salt + str(code)).encode()).hexdigest()


def test_mode():
    return os.environ.get("MM_TEST_APPROVAL") == "1"


def notify(text):
    """Send one message to the user through the notification bot. True when Telegram accepted it."""
    if test_mode():
        text = "TEST from Movie Maker build\n" + text
        counter = store.read_json(store.data_path("test_notify.json"), {"sent": 0})
        if counter["sent"] >= int(os.environ.get("MM_TEST_NOTIFY_MAX") or 0):
            return True                                     # test run: pretend, do not bother the user
        store.write_json(store.data_path("test_notify.json"), {"sent": counter["sent"] + 1})
    try:
        with open(os.path.expanduser(config.NOTIFY_TOKEN_FILE), encoding="utf-8") as f:
            token = f.read().strip()
        data = urllib.parse.urlencode({"chat_id": config.NOTIFY_CHAT, "text": text}).encode()
        urllib.request.urlopen("https://api.telegram.org/bot%s/sendMessage" % token, data, timeout=20).read()
        return True
    except Exception:                                       # never let the token end up in a traceback or log
        return False


def create(what, payload):
    """Send a new code. what: plain-language lines for the message. payload: the batch it approves.

    Returns {"ok": True, "id": "..."} or {"ok": False, "error": "..."}.
    """
    code = "%06d" % secrets.randbelow(1000000)
    aid = secrets.token_hex(4)
    salt = secrets.token_hex(8)
    text = ("🎬 Movie Maker wants to spend Runpod credit\n%s\n\nApproval code: %s  (request %s, valid %d min)\n\n"
            "Type this code into Movie Maker only if YOU asked for this."
            % (what, code, aid, config.APPROVAL_TTL_S // 60))
    if not notify(text):
        return {"ok": False, "error": "could not send the approval code (the notification bot is unreachable) - "
                                      "nothing was started and nothing was spent"}
    with _lock:
        items = _load()
        items[aid] = {"salt": salt, "hash": _hash(salt, code), "expires": time.time() + config.APPROVAL_TTL_S,
                      "tries": 0, "payload": payload}
        store.write_json(_path(), items)
    out = {"ok": True, "id": aid, "valid_s": config.APPROVAL_TTL_S}
    if test_mode():
        out["test_code"] = code
    return out


def verify(aid, code):
    """Check a typed code. Returns (payload, None) once, or (None, "why not")."""
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    with _lock:
        items = _load()                                     # expired ones are already dropped here
        entry = items.get(str(aid or ""))
        if not entry:
            store.write_json(_path(), items)
            return None, "that approval request has expired or was already used - ask for a new code"
        if not hmac.compare_digest(entry["hash"], _hash(entry["salt"], code)):
            entry["tries"] += 1
            if entry["tries"] >= config.APPROVAL_TRIES:
                items.pop(aid)
                store.write_json(_path(), items)
                notify("⚠️ Movie Maker: request %s was cancelled after %d wrong approval codes."
                         % (aid, config.APPROVAL_TRIES))
                return None, "wrong code %d times - this request is cancelled, ask for a new code" % config.APPROVAL_TRIES
            store.write_json(_path(), items)
            return None, "wrong code (%d of %d tries used)" % (entry["tries"], config.APPROVAL_TRIES)
        items.pop(aid)                                      # single use: gone before anything is started
        store.write_json(_path(), items)
        return entry["payload"], None


def discard(aid):
    with _lock:
        items = _load()
        if items.pop(str(aid or ""), None) is not None:
            store.write_json(_path(), items)

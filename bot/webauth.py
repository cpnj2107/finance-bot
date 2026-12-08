"""Login aplikasi web. Dua cara:

- Passcode (bila WEB_PASSCODE_HASH / WEB_PASSCODE diisi): pengguna mengetik passcode.
  Passcode disimpan sebagai hash PBKDF2 di .env (tidak pernah di kode/repository).
- Kode Telegram (bawaan): bot mengirim kode 6 digit sekali pakai, berlaku 5 menit.

Sesi = cookie HttpOnly berlaku WEB_SESSION_DAYS hari; token disimpan di database dalam bentuk hash.
Pengamanan: batas salah per IP & total (kunci 15 menit), jeda pada jawaban salah,
dan pemberitahuan ke Telegram setiap ada yang masuk / saat terkunci.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import logging
import secrets
import threading
import time
import urllib.parse
import urllib.request

from . import config
from .db import DB

log = logging.getLogger("financebot.webauth")

CODE_TTL = 300            # detik
MAX_CODE_REQUESTS = 5     # per 15 menit
MAX_VERIFY_FAILS = 8      # kode Telegram: salah total per 15 menit -> kunci sementara
MAX_PASS_FAILS_IP = 5     # passcode: salah per IP per 15 menit
MAX_PASS_FAILS = 20       # passcode: salah total per 15 menit (semua IP)
PBKDF2_ITER = 200_000
WINDOW = 900

_lock = threading.Lock()
_codes: dict[str, tuple[int, float]] = {}      # hash(kode) -> (user_id, kedaluwarsa)
_requests: list[float] = []
_fails: list[float] = []
_ip_fails: dict[str, list[float]] = {}
_lock_notified = 0.0


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _recent(xs: list[float]) -> list[float]:
    now = time.time()
    return [x for x in xs if now - x < WINDOW]


SCHEMA = """CREATE TABLE IF NOT EXISTS web_sessions (   -- sesi login aplikasi web (token disimpan sebagai hash)
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    device TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    expires TEXT NOT NULL
)"""


def ensure_schema(db: DB):
    db.run(SCHEMA)


# ============================================================ passcode
def hash_passcode(passcode: str, salt: str | None = None, iterations: int = PBKDF2_ITER) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", passcode.encode(), bytes.fromhex(salt), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${dk.hex()}"


def mode() -> str:
    return "passcode" if (config.WEB_PASSCODE_HASH or config.WEB_PASSCODE) else "telegram"


def check_passcode(passcode: str) -> bool:
    passcode = (passcode or "").strip()
    if not passcode or len(passcode) > 128:
        return False
    stored = config.WEB_PASSCODE_HASH
    if stored:
        try:
            algo, it, salt, digest = stored.split("$")
            if algo != "pbkdf2_sha256":
                return False
            return hmac.compare_digest(hash_passcode(passcode, salt, int(it)).split("$")[3], digest)
        except (ValueError, IndexError):
            log.error("WEB_PASSCODE_HASH tidak valid. Atur ulang dengan: sudo financebot passcode")
            return False
    if config.WEB_PASSCODE:
        return hmac.compare_digest(_h(passcode), _h(config.WEB_PASSCODE))
    return False


def passcode_locked(ip: str) -> bool:
    with _lock:
        return (len(_recent(_ip_fails.get(ip, []))) >= MAX_PASS_FAILS_IP
                or len(_recent(_fails)) >= MAX_PASS_FAILS)


def login_passcode(db: DB, passcode: str, ip: str, device: str) -> tuple[int | None, str]:
    """Return (user_id, pesan_error)."""
    global _fails, _lock_notified
    if passcode_locked(ip):
        return None, "Terlalu banyak percobaan salah. Tunggu 15 menit."
    users = login_users(db)
    if not users:
        return None, "Belum ada pengguna. Kirim /start ke bot di Telegram terlebih dahulu."
    if check_passcode(passcode):
        from .book import book_uid
        ids = [u["id"] for u in users]
        first = next((i for i in config.ALLOWED_USER_ID_LIST if i in ids), ids[0])   # urutan di .env, bukan urutan DB
        _notify_async(users, f"🔓 Ada yang masuk ke aplikasi web {html.escape(config.WEB_APP_NAME)}.\nPerangkat: {html.escape(device[:80]) or '-'}\n"
                             "Bukan Anda? Kirim /keluarweb lalu ganti passcode di VPS: <code>sudo financebot passcode</code>")
        return book_uid(first), ""
    now = time.time()
    with _lock:
        _fails = _recent(_fails) + [now]
        _ip_fails[ip] = _recent(_ip_fails.get(ip, [])) + [now]
        for k in [k for k, v in _ip_fails.items() if not _recent(v)]:
            _ip_fails.pop(k, None)
        just_locked = len(_ip_fails[ip]) >= MAX_PASS_FAILS_IP or len(_fails) >= MAX_PASS_FAILS
        notify = just_locked and now - _lock_notified > WINDOW
        if notify:
            _lock_notified = now
    log.warning("Passcode salah dari %s", ip)
    if notify:
        _notify_async(users, f"⚠️ Ada {MAX_PASS_FAILS_IP}+ percobaan passcode salah di aplikasi web (IP {ip}). "
                             "Login dikunci 15 menit. Bila bukan Anda, pertimbangkan mengganti passcode.")
    return None, "Passcode salah."


def _notify_async(users, text: str):
    threading.Thread(target=lambda: [send_telegram(u["chat_id"], text) for u in users], daemon=True).start()


# ============================================================ pengguna & Telegram
def login_users(db: DB):
    """Pengguna yang boleh login web: yang ada di ALLOWED_USER_IDS (atau semua bila kosong) dan sudah /start."""
    users = db.all_users()
    if config.ALLOWED_USER_IDS:
        users = [u for u in users if u["id"] in config.ALLOWED_USER_IDS]
    return [u for u in users if u["chat_id"]]


def send_telegram(chat_id: int, text: str) -> bool:
    base = (config.TELEGRAM_BASE_URL or "https://api.telegram.org").rstrip("/")
    url = f"{base}/bot{config.TOKEN}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text, "parse_mode": "HTML"}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=15) as r:
            return json.loads(r.read().decode()).get("ok", False)
    except Exception as e:  # noqa: BLE001
        log.warning("Gagal mengirim kode login ke Telegram: %s", e)
        return False


def request_code(db: DB, ip: str, device: str) -> tuple[bool, str]:
    with _lock:
        global _requests
        _requests = _recent(_requests)
        if len(_requests) >= MAX_CODE_REQUESTS:
            return False, "Terlalu sering meminta kode. Coba lagi dalam 15 menit."
        _requests.append(time.time())
    users = login_users(db)
    if not users:
        return False, "Belum ada pengguna. Kirim /start ke bot di Telegram terlebih dahulu."
    sent = 0
    for u in users:
        code = f"{secrets.randbelow(10**6):06d}"
        with _lock:
            _codes[_h(code)] = (u["id"], time.time() + CODE_TTL)
        msg = (f"🔐 Kode masuk aplikasi web {html.escape(config.WEB_APP_NAME)}: <code>{code}</code>\n"
               f"Berlaku 5 menit. Perangkat: {html.escape(device[:60]) or '-'}\n\n"
               "Jika Anda tidak sedang masuk ke aplikasi web, abaikan pesan ini dan jangan bagikan kodenya.")
        if send_telegram(u["chat_id"], msg):
            sent += 1
    log.info("Kode login web diminta dari %s, terkirim ke %d pengguna", ip, sent)
    if not sent:
        return False, "Kode gagal dikirim ke Telegram. Pastikan bot berjalan dan terhubung internet."
    return True, "Kode dikirim ke Telegram Anda. Buka chat bot untuk melihatnya."


def verify_code(code: str) -> int | None:
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    with _lock:
        global _fails
        _fails = _recent(_fails)
        if len(_fails) >= MAX_VERIFY_FAILS:
            return None
        now = time.time()
        for k in [k for k, (_, exp) in _codes.items() if exp < now]:
            _codes.pop(k, None)
        hit = _codes.pop(_h(code), None) if len(code) == 6 else None
        if not hit:
            _fails.append(now)
            return None
        return hit[0]


def locked() -> bool:
    with _lock:
        return len(_recent(_fails)) >= MAX_VERIFY_FAILS


def create_session(db: DB, uid: int, device: str) -> str:
    token = secrets.token_urlsafe(32)
    days = config.WEB_SESSION_DAYS
    db.run("INSERT INTO web_sessions(token_hash,user_id,device,expires) VALUES(?,?,?,datetime('now',?))",
           (_h(token), uid, device[:120], f"+{days} days"))
    db.run("DELETE FROM web_sessions WHERE expires < datetime('now')")
    return token


def session_user(db: DB, token: str | None) -> int | None:
    if not token or len(token) > 100:
        return None
    row = db.q1("SELECT user_id FROM web_sessions WHERE token_hash=? AND expires > datetime('now')", (_h(token),))
    if not row:
        return None
    from .book import book_uid
    return book_uid(row["user_id"])   # sesi lama milik anggota -> buku bersama


def end_session(db: DB, token: str | None):
    if token:
        db.run("DELETE FROM web_sessions WHERE token_hash=?", (_h(token),))


if __name__ == "__main__":  # python -m bot.webauth  -> buat hash passcode dari stdin
    import sys

    print(hash_passcode(sys.stdin.readline().strip()))

"""Backup database harian ke Telegram + pemulihan dengan mengirim file backup kembali ke bot.

- Setiap hari (BACKUP_TELEGRAM_TIME, bawaan 03:00) bot mengirim file .db.gz ke admin bot
  (ID pertama di ALLOWED_USER_IDS). Data jadi aman di luar VPS.
- /backup: kirim backup sekarang.
- Pulihkan: kirim file backup (.db.gz) ke bot -> bot memeriksa isinya -> tombol konfirmasi ->
  bot menyala ulang memakai data dari file itu. Data sebelum dipulihkan tetap disimpan (data/sebelum-pulih-*.db).
"""
from __future__ import annotations

import gzip
import io
import logging
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from . import config

log = logging.getLogger("financebot.backup")
PENDING = "restore-pending.db"


# ============================================================ membuat backup
def make_backup(db) -> tuple[bytes, dict]:
    """Salinan konsisten database (aman saat bot berjalan), dikompres gzip."""
    fd, tmp = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        dst = sqlite3.connect(tmp)
        with db.lock:
            db.conn.backup(dst)
        stats = {
            "tx": dst.execute("SELECT COUNT(*) FROM transactions").fetchone()[0],
            "last": dst.execute("SELECT MAX(date) FROM transactions").fetchone()[0] or "-",
            "users": dst.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        }
        dst.close()
        raw = Path(tmp).read_bytes()
    finally:
        Path(tmp).unlink(missing_ok=True)
    return gzip.compress(raw, 6), stats


def admin_chat(db) -> int | None:
    ids = config.ALLOWED_USER_ID_LIST or [u["id"] for u in db.all_users()]
    for i in ids:
        u = db.user(i)
        if u and u["chat_id"]:
            return u["chat_id"]
    return None


def filename() -> str:
    name = "".join(ch for ch in config.WEB_APP_NAME.lower() if ch.isalnum()) or "keuangan"
    return f"backup-{name}-{datetime.now():%Y%m%d-%H%M}.db.gz"


def caption(stats: dict, auto: bool) -> str:
    return (f"💾 <b>Backup {'harian' if auto else 'manual'} {config.WEB_APP_NAME}</b>\n"
            f"{stats['tx']} transaksi · terakhir {stats['last']} · {stats['users']} pengguna\n\n"
            "Simpan pesan ini (jangan dihapus). Untuk memulihkan data, kirim file ini kembali ke bot.\n"
            "⚠️ Berisi seluruh data keuangan: jangan diteruskan ke orang lain.")


async def send_backup(bot, db, chat_id: int, auto: bool = False):
    data, stats = make_backup(db)
    if len(data) > 49 * 1024 * 1024:
        await bot.send_message(chat_id, "⚠️ Backup terlalu besar untuk dikirim lewat Telegram (maks 50 MB).")
        return
    from telegram import InputFile
    await bot.send_document(chat_id, InputFile(io.BytesIO(data), filename=filename()),
                            caption=caption(stats, auto), parse_mode="HTML", disable_notification=auto)


async def job_backup(ctx):
    from .handlers import db
    chat = admin_chat(db)
    if not chat:
        return
    try:
        await send_backup(ctx.bot, db, chat, auto=True)
        log.info("Backup harian terkirim ke Telegram")
    except Exception:  # noqa: BLE001
        log.exception("Backup harian ke Telegram gagal")


# ============================================================ pemulihan
def check_backup(data: bytes) -> tuple[Path | None, str]:
    """Ekstrak & periksa file backup. Return (path file sementara, keterangan/pesan error)."""
    try:
        raw = gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data
    except OSError:
        return None, "File rusak (bukan gzip yang valid)."
    if not raw.startswith(b"SQLite format 3"):
        return None, "Ini bukan file backup database bot."
    tmp = config.DB_PATH.parent / (PENDING + ".check")
    tmp.write_bytes(raw)
    try:
        c = sqlite3.connect(str(tmp))
        ok = c.execute("PRAGMA integrity_check").fetchone()[0]
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if ok != "ok" or not {"transactions", "accounts", "users"} <= tables:
            c.close()
            tmp.unlink(missing_ok=True)
            return None, "File backup rusak atau tidak lengkap."
        n = c.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        last = c.execute("SELECT MAX(date) FROM transactions").fetchone()[0] or "-"
        c.close()
    except sqlite3.Error as e:
        tmp.unlink(missing_ok=True)
        return None, f"File backup tidak bisa dibaca: {e}"
    return tmp, f"{n} transaksi, transaksi terakhir {last}"


def confirm_restore() -> bool:
    tmp = config.DB_PATH.parent / (PENDING + ".check")
    if not tmp.exists():
        return False
    tmp.replace(config.DB_PATH.parent / PENDING)
    return True


def apply_pending(db_path: str):
    """Dipanggil sebelum database dibuka (DB.__init__): pasang file pulihan bila ada."""
    path = Path(db_path)
    pending = path.parent / PENDING
    if not pending.exists():
        return
    try:
        if path.exists():
            c = sqlite3.connect(str(path))
            c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            c.close()
            keep = path.parent / f"sebelum-pulih-{datetime.now():%Y%m%d-%H%M%S}.db"
            shutil.copy2(path, keep)
        for ext in ("-wal", "-shm"):
            Path(str(path) + ext).unlink(missing_ok=True)
        pending.replace(path)
        log.warning("Database dipulihkan dari file backup")
    except Exception:  # noqa: BLE001
        log.exception("Gagal memasang file pulihan; database lama tetap dipakai")

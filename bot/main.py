"""Titik masuk aplikasi: python -m bot.main"""
from __future__ import annotations

import logging
import os
import sys
from datetime import time
from logging.handlers import RotatingFileHandler
from zoneinfo import ZoneInfo

from telegram import BotCommand, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, MessageHandler, PicklePersistence,
                          filters)

from . import config
from . import handlers as h
from . import inbox_bot as ib
from . import webcmds

# Saat berjalan di background (pythonw) tidak ada konsol: arahkan output ke devnull agar tidak error
if sys.stdout is None or sys.stderr is None:
    sys.stdout = sys.stderr = open(os.devnull, "w")

LOG_FILE = config.DB_PATH.parent / "bot.log"
_fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_handlers: list[logging.Handler] = [RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8")]
if sys.stderr and getattr(sys.stderr, "name", "") != os.devnull:
    _handlers.append(logging.StreamHandler())
logging.basicConfig(format=_fmt, level=logging.INFO, handlers=_handlers)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("apscheduler").setLevel(logging.WARNING)
log = logging.getLogger("financebot")

COMMANDS = [
    ("start", "Mulai & menu utama", h.cmd_start),
    ("bantuan", "Panduan lengkap", h.cmd_help),
    ("laporan", "Ringkasan keuangan [hari|minggu|bulan|tahun]", h.cmd_laporan),
    ("saldo", "Saldo semua dompet", h.cmd_saldo),
    ("riwayat", "Daftar transaksi", h.cmd_riwayat),
    ("tanya", "Tanya keuangan: berapa habis buat kopi bulan ini?", h.cmd_tanya),
    ("cari", "Cari transaksi", h.cmd_cari),
    ("grafik", "Grafik pengeluaran & tren", h.cmd_grafik),
    ("insight", "Analisis otomatis", h.cmd_insight),
    ("budget", "Lihat/atur budget", h.cmd_budget),
    ("dompet", "Kelola dompet/rekening", h.cmd_dompet),
    ("kategori", "Kelola kategori", h.cmd_kategori),
    ("target", "Target tabungan", h.cmd_target),
    ("hutang", "Catat/lihat hutang", h.cmd_hutang),
    ("piutang", "Catat piutang", h.cmd_piutang),
    ("bayar", "Pelunasan hutang/piutang", h.cmd_bayar),
    ("rutin", "Transaksi rutin otomatis", h.cmd_rutin),
    ("tx", "Buka transaksi berdasarkan nomor: /tx 21 22", h.cmd_tx),
    ("hapus", "Hapus transaksi", h.cmd_hapus),
    ("undo", "Batalkan transaksi terakhir", h.cmd_undo),
    ("export", "Export Excel", h.cmd_export),
    ("csv", "Export CSV", h.cmd_csv),
    ("backup", "Kirim backup database sekarang", ib.cmd_backup),
    ("gmail", "Sambungkan Gmail (email transaksi otomatis)", ib.cmd_gmail),
    ("laporanpdf", "Laporan bulanan PDF [lalu|2026-11]", ib.cmd_laporanpdf),
    ("pengingat", "Pengingat harian on/off", h.cmd_pengingat),
    ("dashboard", "Link aplikasi web", webcmds.cmd_dashboard),
    ("keluarweb", "Keluar dari aplikasi web di semua perangkat", webcmds.cmd_keluarweb),
    ("versi", "Versi aplikasi", h.cmd_versi),
    ("update", "Cek pembaruan aplikasi (VPS)", h.cmd_update),
]
ALIASES = {"help": h.cmd_help, "menu": h.cmd_start, "report": h.cmd_laporan, "balance": h.cmd_saldo}


async def post_init(app: Application):
    await app.bot.set_my_commands([BotCommand(c, d) for c, d, _ in COMMANDS])
    # jalankan transaksi rutin yang tertunda saat bot mati
    app.job_queue.run_once(h.job_recurring, 5)
    try:
        await h.announce_menu(app)
    except Exception:  # noqa: BLE001
        log.exception("pengumuman menu gagal")
    log.info("Bot siap. Versi %s", config.app_version())


async def on_error(update, ctx):
    log.exception("Error saat memproses update", exc_info=ctx.error)
    try:
        if isinstance(update, Update) and update.effective_message:
            await update.effective_message.reply_text("⚠️ Terjadi kesalahan. Coba lagi ya.")
    except Exception:  # noqa: BLE001
        pass


def build_app(request=None) -> Application:
    if not config.TOKEN:
        log.error("TELEGRAM_BOT_TOKEN belum diisi. Salin .env.example menjadi .env lalu isi tokennya.")
        raise SystemExit(3)
    persistence = PicklePersistence(filepath=str(config.DB_PATH.parent / "bot_state.pickle"))
    builder = Application.builder().token(config.TOKEN).persistence(persistence).post_init(post_init)
    base = os.getenv("TELEGRAM_BASE_URL")  # hanya untuk pengujian (server Telegram tiruan)
    if base:
        builder = builder.base_url(base.rstrip("/") + "/bot").base_file_url(base.rstrip("/") + "/file/bot")
    if request is not None:  # dipakai simulator/test
        builder = builder.request(request[0]).get_updates_request(request[1])
    app = builder.concurrent_updates(True).build()

    for cmd, _, fn in COMMANDS:
        app.add_handler(CommandHandler(cmd, fn))
    for cmd, fn in ALIASES.items():
        app.add_handler(CommandHandler(cmd, fn))
    app.add_handler(CallbackQueryHandler(ib.on_inbox_cb, pattern=r"^ibx:"))
    app.add_handler(CallbackQueryHandler(ib.on_restore_cb, pattern=r"^rst:"))
    app.add_handler(CallbackQueryHandler(h.on_album_cb, pattern=r"^al:"))
    app.add_handler(CallbackQueryHandler(h.on_menu_cb, pattern=r"^(mn|ct):"))
    app.add_handler(CallbackQueryHandler(h.on_voice_cb, pattern=r"^vc:"))
    app.add_handler(CallbackQueryHandler(h.on_callback))
    app.add_handler(MessageHandler(filters.Document.FileExtension("gz") | filters.Document.FileExtension("db"),
                                   ib.on_backup_file))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO | filters.VIDEO_NOTE, h.on_voice))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.ALL, h.on_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, h.on_text))
    app.add_error_handler(on_error)

    tz = ZoneInfo(config.TIMEZONE)
    jq = app.job_queue
    jq.run_daily(h.job_recurring, time(0, 5, tzinfo=tz), name="recurring")
    jq.run_daily(h.job_monthly, time(8, 0, tzinfo=tz), name="monthly")
    if config.BACKUP_TELEGRAM:
        from .tgbackup import job_backup
        bh, bm = (int(x) for x in config.BACKUP_TELEGRAM_TIME.split(":"))
        jq.run_daily(job_backup, time(bh, bm, tzinfo=tz), name="tg_backup")
    if config.DAILY_REMINDER:
        hh, mm = (int(x) for x in config.DAILY_REMINDER.split(":"))
        jq.run_daily(h.job_daily, time(hh, mm, tzinfo=tz), name="daily")
    return app


def _ensure_event_loop():
    """Python 3.14+ tidak lagi membuat event loop otomatis di thread utama,
    sedangkan run_polling() memanggil asyncio.get_event_loop(). Buat loop baru secara eksplisit
    (juga dipakai ulang saat mencoba menyambung kembali setelah gagal)."""
    import asyncio

    asyncio.set_event_loop(asyncio.new_event_loop())


_lock_handle = None


def _single_instance() -> bool:
    """Kunci file agar bot tidak berjalan dua kali (mis. autostart + run.bat)."""
    global _lock_handle
    path = config.DB_PATH.parent / "bot.lock"
    _lock_handle = open(path, "a+")
    try:
        if sys.platform == "win32":
            import msvcrt

            _lock_handle.seek(0)
            msvcrt.locking(_lock_handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(_lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def main():
    if not _single_instance():
        msg = ("Bot sudah berjalan (kemungkinan di background). Tutup dulu dengan hentikan_bot.bat "
               "sebelum menjalankan lagi.")
        log.error(msg)
        print("\n" + msg)
        sys.exit(4)  # kode 4: sudah berjalan (systemd tidak perlu mencoba ulang)
    import atexit

    pid_file = config.DB_PATH.parent / "bot.pid"
    pid_file.write_text(str(os.getpid()))
    atexit.register(lambda: pid_file.unlink(missing_ok=True))

    from telegram.error import InvalidToken, NetworkError, TimedOut

    from . import web

    from .book import merge_members

    try:
        n = merge_members(h.db)
        if n:
            log.info("Buku bersama aktif: %d transaksi anggota digabung ke buku pemilik", n)
    except Exception:  # noqa: BLE001
        log.exception("Gagal menggabungkan data buku bersama")
    web.start(h.db)
    delay = 10
    while True:
        _ensure_event_loop()
        try:
            app = build_app()
            log.info("Menjalankan bot (polling)… log: %s", LOG_FILE)
            app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=False)
            break  # berhenti normal (Ctrl+C / dimatikan)
        except InvalidToken:
            log.error("TELEGRAM_BOT_TOKEN tidak valid. Periksa file .env.")
            sys.exit(3)  # kode 3: token salah (systemd tidak perlu mencoba ulang)
        except (NetworkError, TimedOut, OSError) as e:
            # umum terjadi saat komputer baru menyala dan internet belum siap
            log.warning("Belum bisa terhubung ke Telegram (%s). Coba lagi dalam %s detik…", e, delay)
            import time as _time

            _time.sleep(delay)
            delay = min(delay * 2, 300)
        except Exception:
            # catat ke bot.log agar terlihat di notifikasi auto-update / `financebot log`
            log.exception("Bot berhenti karena error")
            sys.exit(1)


if __name__ == "__main__":
    main()

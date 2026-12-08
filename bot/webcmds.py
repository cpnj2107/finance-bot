"""Perintah Telegram untuk aplikasi web: /dashboard (alamat aplikasi) dan /keluarweb."""
from __future__ import annotations

from telegram import Update

from . import config
from .handlers import db, guard, reply


@guard
async def cmd_dashboard(update: Update, ctx):
    from . import web

    links = web.urls()
    if not links:
        return await reply(update, "Aplikasi web belum aktif. Pastikan WEB_ENABLED=1 di file .env lalu jalankan ulang bot.")
    if config.WEB_PUBLIC_URL:
        lines = ["📱 <b>Aplikasi web Keuangan</b>", "", config.WEB_PUBLIC_URL, "",
                 "Buka di HP/laptop, tekan <b>Kirim kode ke Telegram</b>, lalu masukkan kode yang saya kirim di sini.",
                 "Di HP, pilih menu browser → <b>Tambahkan ke layar utama</b> agar bisa dibuka seperti aplikasi.",
                 "", "Keluar dari semua perangkat: /keluarweb"]
    else:
        lines = ["🖥 <b>Aplikasi web</b>", "", f"Di komputer yang menjalankan bot:\n{links[0]}"]
        if len(links) > 1:
            lines.append(f"\nDari HP/laptop lain di WiFi yang sama:\n{links[1]}")
        lines.append("\nMasuk dengan kode yang dikirim bot ke Telegram.")
    await reply(update, "\n".join(lines))


@guard
async def cmd_keluarweb(update: Update, ctx):
    uid = update.effective_user.id
    n = db.q1("SELECT COUNT(*) n FROM web_sessions WHERE user_id=?", (uid,))["n"]
    db.run("DELETE FROM web_sessions WHERE user_id=?", (uid,))
    await reply(update, f"🔒 {n} sesi aplikasi web diakhiri. Semua perangkat harus masuk ulang dengan kode baru.")

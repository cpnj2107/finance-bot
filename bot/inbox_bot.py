"""Perintah & tombol Telegram untuk: email Gmail (/gmail, kartu Simpan/Abaikan) dan backup/pemulihan."""
from __future__ import annotations

import asyncio
import html
import io

from telegram import InlineKeyboardButton as B
from telegram import InlineKeyboardMarkup as K
from telegram import InputFile, Update

from . import config, inbox, tgbackup
from .handlers import HTML, _uid, db, guard, reply, tx_card, tx_kb


# ============================================================ Gmail
@guard
async def cmd_gmail(update: Update, ctx):
    if not config.WEB_PUBLIC_URL:
        return await reply(update, "Sambungan Gmail butuh aplikasi web dengan domain (HTTPS).\n"
                                   "Pasang dulu di VPS: <code>sudo financebot domain NAMA-DOMAIN</code>")
    key = inbox.new_key(db, update.effective_user.id)
    script = inbox.script_text(config.WEB_PUBLIC_URL + "/api/inbox", key)
    steps = (
        "📧 <b>Sambungkan Gmail</b>\n"
        "Email transaksi (bank, e-wallet, Grab/Gojek, Tokopedia, dll.) akan muncul di sini sebagai kartu "
        "<b>✅ Simpan / ❌ Abaikan</b>. Tidak ada yang tersimpan tanpa persetujuan Anda.\n\n"
        "<b>Langkah</b> (lebih mudah di laptop):\n"
        "1. Buka <b>script.google.com</b> → <b>Proyek baru</b> (login dengan Gmail yang menerima email bank).\n"
        "2. Hapus isi editor, lalu salin-tempel <b>seluruh isi file terlampir</b>. Klik 💾 Simpan.\n"
        "3. Pilih fungsi <code>pasang</code> di atas, klik <b>▶ Jalankan</b>.\n"
        "4. Muncul permintaan izin → <b>Tinjau izin</b> → pilih akun → <b>Lanjutan</b> → "
        "<b>Buka … (tidak aman)</b> → <b>Izinkan</b>. (Peringatan ini wajar untuk skrip buatan sendiri.)\n"
        "5. Selesai. Skrip memeriksa email baru tiap 5 menit, mulai dari 3 hari terakhir.\n\n"
        "🔐 Kunci di file ini rahasia. Kirim /gmail lagi kapan saja untuk membuat kunci baru "
        "(kunci lama otomatis tidak berlaku).")
    await reply(update, steps)
    await update.effective_message.reply_document(
        InputFile(io.BytesIO(script.encode()), filename="skrip-gmail-keuangan.txt"),
        caption="Salin seluruh isi file ini ke script.google.com")


async def _show(q, item):
    text, kb = inbox.card(db, item)
    markup = K([[B(b["text"], callback_data=b["callback_data"]) for b in row] for row in kb])
    try:
        await q.edit_message_text(text, parse_mode=HTML, reply_markup=markup)
    except Exception:  # noqa: BLE001 (pesan tidak berubah)
        pass


def _acc_picker(book: int, prefix: str, item_id: int) -> K:
    rows, row = [], []
    for a in db.accounts(book):
        row.append(B(a["name"][:24], callback_data=f"ibx:{prefix}:{item_id}:{a['id']}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([B("⬅️ Kembali", callback_data=f"ibx:bk:{item_id}")])
    return K(rows)


@guard
async def on_inbox_cb(update: Update, ctx):
    from .categorizer import categorize, learn_from

    q = update.callback_query
    parts = (q.data or "").split(":")
    await q.answer()
    act, item_id = parts[1], int(parts[2])
    item = inbox.get_item(db, item_id)
    if not item or item["book"] != _uid(update):
        return await q.edit_message_text("Email ini tidak ditemukan.")
    if item["status"] != "pending":
        done = {"saved": "sudah disimpan", "ignored": "sudah diabaikan"}.get(item["status"], item["status"])
        return await q.edit_message_reply_markup(None) if done else None
    d = item["draft"]

    if act == "ok":
        try:
            tx_id = await asyncio.to_thread(inbox.save, db, item, update.effective_user.id)
        except ValueError as e:
            return await q.message.reply_text(f"⚠️ {e}")
        t = db.get_tx(tx_id)
        if t["type"] != "transfer" and t["merchant"]:
            learn_from(db, item["book"], t["note"], t["merchant"], t["category_id"])
        return await q.edit_message_text(tx_card(t) + "\n📧 dari email", parse_mode=HTML,
                                         reply_markup=tx_kb(tx_id, t["type"]))
    if act == "no":
        db.run("UPDATE inbox_items SET status='ignored' WHERE id=?", (item_id,))
        return await q.edit_message_text(f"❌ Diabaikan: {html.escape(d['label'])} · {html.escape(d['note'][:60])}",
                                         parse_mode=HTML)
    if act == "fl":   # balik: pindah dana <-> pengeluaran
        if d["type"] == "transfer":
            d.update(type="expense", reason="", to_name="", to_account_id=None)
            d["category_id"] = categorize(db, item["book"], d.get("merchant") or d["note"], "expense")[0]["id"]
            d["note"] = (d.get("merchant") or d["label"])[:120]
        else:
            d.update(type="transfer", reason="pindah dana (ditandai manual)", category_id=None)
            d["note"] = f"Pindah dana ke {d.get('to_name') or d.get('merchant') or 'dompet lain'}"
        inbox.update_draft(db, item_id, d)
        item["draft"] = d
        if d["type"] == "transfer" and not (d.get("to_name") or d.get("to_account_id")):
            return await q.edit_message_reply_markup(_acc_picker(item["book"], "to", item_id))
        return await _show(q, item)
    if act == "pt":
        return await q.edit_message_reply_markup(_acc_picker(item["book"], "to", item_id))
    if act == "pf":
        return await q.edit_message_reply_markup(_acc_picker(item["book"], "fa", item_id))
    if act in ("to", "fa"):
        acc_id = int(parts[3])
        if not db.q1("SELECT id FROM accounts WHERE id=? AND user_id=?", (acc_id, item["book"])):
            return
        d["to_account_id" if act == "to" else "from_account_id"] = acc_id
        if act == "to":
            d["note"] = f"Pindah dana ke {db.q1('SELECT name FROM accounts WHERE id=?', (acc_id,))['name']}"
        inbox.update_draft(db, item_id, d)
        item["draft"] = d
        return await _show(q, item)
    if act == "bk":
        return await _show(q, item)


# ============================================================ laporan PDF
@guard
async def cmd_laporanpdf(update: Update, ctx):
    """/laporanpdf · /laporanpdf lalu · /laporanpdf 2026-11 · /laporanpdf november 2026"""
    import re
    from datetime import date

    from . import pdfreport
    from .utils import BULAN, month_range, today

    arg = " ".join(ctx.args or []).strip().lower()
    t = today()
    y, m = t.year, t.month
    if arg in ("lalu", "kemarin", "bulanlalu", "bulan lalu"):
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    elif arg:
        mm = re.match(r"^(\d{4})-(\d{1,2})$", arg) or re.match(r"^(\d{1,2})[/-](\d{4})$", arg)
        if mm:
            a, b = int(mm.group(1)), int(mm.group(2))
            y, m = (a, b) if a > 12 else (b, a)
        else:
            w = arg.split()
            if w and w[0] in BULAN:
                m = BULAN[w[0]]
                y = int(w[1]) if len(w) > 1 and w[1].isdigit() else (y if m <= t.month else y - 1)
            else:
                return await reply(update, "Contoh: <code>/laporanpdf</code> (bulan ini), <code>/laporanpdf lalu</code>, "
                                           "<code>/laporanpdf 2026-11</code>, <code>/laporanpdf november</code>")
    if not 1 <= m <= 12 or not 2000 <= y <= 2100:
        return await reply(update, "Bulan tidak valid.")
    s, e = month_range(y, m)
    await update.effective_chat.send_action("upload_document")
    pdf = await asyncio.to_thread(pdfreport.build, db, _uid(update), s, min(e, max(s, t)) if s <= t else e)
    await update.effective_message.reply_document(
        InputFile(io.BytesIO(pdf), filename=pdfreport.filename(s, e)),
        caption=f"📄 Laporan {s:%m/%Y}" + (" (bulan berjalan, sampai hari ini)" if s <= t <= e else ""))


# ============================================================ backup & pemulihan
@guard
async def cmd_backup(update: Update, ctx):
    await tgbackup.send_backup(ctx.bot, db, update.effective_chat.id, auto=False)


def _is_admin(update: Update) -> bool:
    ids = config.ALLOWED_USER_ID_LIST
    return (not ids) or update.effective_user.id == ids[0]


@guard
async def on_backup_file(update: Update, ctx):
    """File .db / .db.gz dikirim ke bot = permintaan pemulihan."""
    doc = update.effective_message.document
    if not _is_admin(update):
        return await reply(update, "Hanya admin bot (ID pertama di ALLOWED_USER_IDS) yang bisa memulihkan backup.")
    if doc.file_size and doc.file_size > 20 * 1024 * 1024:
        return await reply(update, "File terlalu besar untuk diunduh bot (maks 20 MB).")
    data = bytes(await (await doc.get_file()).download_as_bytearray())
    path, info = await asyncio.to_thread(tgbackup.check_backup, data)
    if not path:
        return await reply(update, f"⚠️ {info}")
    await reply(update, f"🗄 File backup valid: <b>{html.escape(info)}</b>.\n\n"
                        "Pulihkan sekarang? Data saat ini akan <b>diganti</b> isi file ini "
                        "(data sekarang tetap disimpan sebagai cadangan di VPS).",
                K([[B("♻️ Ya, pulihkan", callback_data="rst:ok"), B("Batal", callback_data="rst:no")]]))


@guard
async def on_restore_cb(update: Update, ctx):
    q = update.callback_query
    await q.answer()
    if not _is_admin(update):
        return
    if q.data == "rst:no":
        (config.DB_PATH.parent / (tgbackup.PENDING + ".check")).unlink(missing_ok=True)
        return await q.edit_message_text("Pemulihan dibatalkan. Data tidak berubah.")
    if not tgbackup.confirm_restore():
        return await q.edit_message_text("File pulihan sudah tidak ada. Kirim ulang file backup-nya.")
    await q.edit_message_text("♻️ Memulihkan… bot menyala ulang dalam ±15 detik, lalu cek /saldo.\n"
                              "(Di komputer Windows: jalankan ulang run.bat.)")
    asyncio.get_running_loop().call_later(2, ctx.application.stop_running)

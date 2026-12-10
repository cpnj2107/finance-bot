"""Semua handler Telegram: perintah, pesan teks, foto/dokumen, tombol inline."""
from __future__ import annotations

import asyncio
import functools
import io
import logging
import re
import secrets
import time
from datetime import date, timedelta

from telegram import (InlineKeyboardButton as B, InlineKeyboardMarkup as K, InputFile, ReplyKeyboardMarkup,
                      Update)
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from . import config, reports
from .categorizer import categorize, learn_from
from .db import DB, next_occurrence
from .exporter import export_csv, export_excel, parse_statement
from .ocr import extract_text
from .receipt_parser import parse_ocr, parse_receipt
from .book import ACTOR, book_uid, members
from .text_parser import parse_message
from .utils import (NAMA_BULAN, esc, parse_amount, parse_date_text, period_range, progress_bar, rupiah,
                    today)

log = logging.getLogger(__name__)
HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
db = DB()
HTML = ParseMode.HTML

MAIN_KB = ReplyKeyboardMarkup(
    [["✍️ Catat", "📷 Scan", "👛 Saldo"],
     ["📊 Laporan", "📜 Riwayat", "☰ Menu"]],
    resize_keyboard=True, is_persistent=True,
    input_field_placeholder="cth: makan siang 25rb  •  kirim foto struk",
)
MENU_KB_VERSION = 2


def more_menu_kb() -> K:
    return K([
        [B("🎯 Budget", callback_data="mn:budget"), B("📈 Grafik", callback_data="mn:grafik"),
         B("🔍 Insight", callback_data="mn:insight")],
        [B("🏁 Target", callback_data="mn:target"), B("🤝 Hutang/Piutang", callback_data="mn:hutang"),
         B("🔁 Rutin", callback_data="mn:rutin")],
        [B("📄 Laporan PDF", callback_data="mn:laporanpdf"), B("📗 Excel", callback_data="mn:export"),
         B("🌐 Aplikasi web", callback_data="mn:dashboard")],
        [B("👛 Dompet", callback_data="mn:dompet"), B("🏷 Kategori", callback_data="mn:kategori"),
         B("💾 Backup", callback_data="mn:backup")],
        [B("❓ Bantuan", callback_data="mn:bantuan")],
    ])


CATAT_TEXT = ("✍️ <b>Catat transaksi</b> — cukup ketik di kolom chat:\n"
              "• <code>makan siang 25rb</code>\n"
              "• <code>kopi 18rb @gopay kemarin</code>\n"
              "• <code>+5jt gaji @bca</code>  (pemasukan)\n"
              "• <code>tf 500rb bca ke gopay</code>  (pindah dana)\n"
              "• Banyak sekaligus: tulis per baris / tempel daftar dari Catatan HP.\n"
              "• 🎙️ Atau kirim <b>pesan suara</b>: <i>“makan siang dua puluh lima ribu, parkir lima ribu”</i>\n\n"
              "Atau pilih jenisnya dulu, lalu ketik keterangan & nominal:")
CATAT_KB = K([[B("💸 Pengeluaran", callback_data="ct:expense"), B("💰 Pemasukan", callback_data="ct:income"),
               B("🔁 Pindah dana", callback_data="ct:transfer")]])
SCAN_TEXT = ("📷 <b>Scan bukti</b>\n"
             "Kirim <b>foto struk, screenshot bukti transfer/m-banking, atau PDF invoice</b> ke chat ini.\n\n"
             "• <b>Bisa beberapa sekaligus</b>: pilih hingga 10 foto lalu kirim sebagai album → dibaca berurutan, "
             "lalu satu ringkasan dengan tombol <b>Simpan semua</b>.\n"
             "• Top-up e-wallet milik sendiri & transfer ke rekening sendiri dicatat sebagai <b>pindah dana</b>.\n"
             "• Tips: foto tegak lurus, terang, seluruh struk masuk bingkai.\n"
             "• Tambahkan keterangan pada foto, mis. <code>@gopay</code>, untuk memilih dompet.")

HELP = """<b>🤖 Asisten Keuangan — Panduan</b>

<b>✍️ Catat manual</b> (cukup ketik):
• <code>makan siang 25rb</code>
• <code>kopi 18.000 @gopay kemarin #kantor</code>
• <code>+5jt gaji @bca</code>  atau  <code>gaji 5jt</code>
• <code>bensin 50k tgl 3/12</code>
• <code>tf 1jt bca ke dana</code>  (pindah saldo antar dompet)
• Kategori paksa: <code>kopi 20rb /hiburan</code>
• Banyak sekaligus: tulis per baris.
• 🎙️ Atau kirim <b>pesan suara</b>, mis. “makan siang dua puluh lima ribu, parkir lima ribu pakai gopay” → bot menampilkan yang terdengar, Anda tekan Simpan.

<b>❓ Tanya</b> (ketik atau ucapkan): <code>berapa habis buat kopi bulan ini?</code> · <code>pengeluaran istri minggu ini?</code> · <code>transaksi terbesar november</code> · /tanya untuk contoh lain

<b>📸 Catat otomatis</b>
Kirim <b>foto struk</b>, <b>screenshot bukti transfer</b>, atau <b>PDF invoice</b>. Bot membaca total, tanggal, merchant/penerima, bank, no. referensi, lalu meminta konfirmasi. Duplikat otomatis terdeteksi.
Dompet dipilih otomatis: bukti m-BCA → dompet BCA, DANA → DANA (dibuat otomatis bila belum ada); struk bayar TUNAI → Tunai.
Struk belanja berisi banyak barang: rincian barang ikut tersimpan (tombol 🧾 Rincian), dan bisa <b>✂️ dipecah per kategori</b> (makanan, perawatan diri, kebutuhan rumah) dengan jumlah tetap sama dengan total struk.
Kirim file <b>CSV/XLSX mutasi rekening</b> untuk import massal.

<b>📊 Laporan & analisis</b>
/laporan [hari|minggu|bulan|bulanlalu|tahun|12/2026]
/grafik [periode] · /insight · /riwayat · /cari kata

<b>👛 Dompet</b>
/saldo · /dompet tambah BCA bank 2jt · /dompet default BCA · /dompet hapus BCA
/dompet koreksi BCA 1.750.000 (samakan saldo dengan aplikasi bank)

<b>🎯 Budget</b>: /budget · /budget makan 1,5jt · /budget total 6jt · /budget hapus makan
<b>🏁 Target tabungan</b>: /target · /target tambah Laptop 12jt 31/12/2027 · /target isi 1 500rb
<b>🤝 Hutang/Piutang</b>: /hutang Budi 500rb · /piutang Andi 200rb · /hutang · /bayar 3 100rb
<b>🔁 Transaksi rutin</b>: /rutin tambah bulanan 25 1,5jt sewa kos @bca · /rutin · /rutin hapus 2
<b>🏷 Kategori</b>: /kategori · /kategori tambah Kucing pengeluaran 🐱 · /kategori kata Kucing whiskas,pasir

<b>⚙️ Lainnya</b>
/hapus [id] · /undo (hapus transaksi terakhir)
/export [periode] (Excel) · /csv · /backup (file database)
/pengingat on|off
/dashboard (link dashboard web di browser)
/versi · /update (cek pembaruan aplikasi di VPS)"""


# ====================================================================== util
def guard(fn):
    """Batasi akses ke ALLOWED_USER_IDS & pastikan user terdaftar."""
    @functools.wraps(fn)
    async def wrapper(update: Update, ctx: ContextTypes.DEFAULT_TYPE, *a, **kw):
        u = update.effective_user
        if not u:
            return
        if config.ALLOWED_USER_IDS and u.id not in config.ALLOWED_USER_IDS:
            if update.effective_message:
                await update.effective_message.reply_text(
                    f"⛔ Akses ditolak. ID Telegram Anda: <code>{u.id}</code>\n"
                    "Tambahkan ID ini ke ALLOWED_USER_IDS di file .env.", parse_mode=HTML)
            return
        book = book_uid(u.id)
        db.ensure_user(u.id, u.full_name, update.effective_chat.id, with_defaults=(book == u.id))
        if book != u.id and not db.user(book):
            db.ensure_user(book, "", None)   # pemilik buku belum pernah /start
        ACTOR.set(u.id)
        return await fn(update, ctx, *a, **kw)
    return wrapper


def _uid(update: Update) -> int:
    """ID buku keuangan untuk pengguna ini (buku bersama: milik ID pertama di ALLOWED_USER_IDS)."""
    return book_uid(update.effective_user.id)


async def reply(update: Update, text: str, kb=None, **kw):
    msg = update.effective_message
    return await msg.reply_text(text, parse_mode=HTML, reply_markup=kb, disable_web_page_preview=True, **kw)


def _args(ctx) -> list[str]:
    return list(ctx.args or [])


def tx_card(t) -> str:
    icon = {"expense": "💸", "income": "💰", "transfer": "🔁"}[t["type"]]
    jenis = {"expense": "Pengeluaran", "income": "Pemasukan", "transfer": "Transfer"}[t["type"]]
    d = date.fromisoformat(t["date"])
    lines = [f"{icon} <b>{jenis} tercatat</b>  <code>#{t['id']}</code>",
             f"Nominal : <b>{rupiah(t['amount'])}</b>"]
    if t["type"] == "transfer":
        lines.append(f"Dompet  : {esc(t['acc_name'])} → {esc(t['to_acc_name'])}")
    else:
        lines.append(f"Kategori: {t['cat_icon'] or ''} {esc(t['cat_name'] or '-')}")
        lines.append(f"Dompet  : {esc(t['acc_name'] or '-')}")
    lines.append(f"Tanggal : {d:%d/%m/%Y}")
    if t["note"]:
        lines.append(f"Catatan : {esc(t['note'])}")
    if t["merchant"] and t["merchant"] != t["note"]:
        lines.append(f"Pihak   : {esc(t['merchant'])}")
    if t["ref_no"]:
        lines.append(f"No. ref : <code>{esc(t['ref_no'])}</code>")
    if "by_name" in t.keys() and t["by_name"]:
        lines.append(f"Dicatat : {esc(t['by_name'])}")
    n_items = db.item_count(t["id"])
    if n_items:
        lines.append(f"Barang  : {n_items} item (🧾 Rincian)")
    return "\n".join(lines)


def items_text(t) -> str:
    items = db.tx_items(t["id"], t["user_id"])
    if not items:
        return "Transaksi ini tidak punya rincian barang."
    lines = [f"🧾 <b>Rincian barang</b> — <code>#{t['id']}</code> {esc(t['note'] or '')}", ""]
    for it in items[:60]:
        qty = f" ×{it['qty']:g}" if it["qty"] and it["qty"] != 1 else ""
        lines.append(f"• {esc(it['name'])}{qty} — {rupiah(it['amount'])}")
    if len(items) > 60:
        lines.append(f"… +{len(items) - 60} barang")
    s = sum(it["amount"] for it in items)
    lines.append(f"\nJumlah barang terbaca: {rupiah(s)} · total transaksi: {rupiah(t['amount'])}")
    if abs(s - t["amount"]) >= 1:
        lines.append("<i>Selisih = barang yang tidak terbaca OCR / diskon / pembagian proporsional.</i>")
    return "\n".join(lines)


def tx_kb(tx_id: int, type_: str) -> K:
    rows = []
    if type_ != "transfer":
        rows.append([B("🏷 Kategori", callback_data=f"tc:{tx_id}"), B("👛 Dompet", callback_data=f"ta:{tx_id}"),
                     B("🔄 Jenis", callback_data=f"tf:{tx_id}")])
    rows.append([B("💵 Nominal", callback_data=f"te:{tx_id}:amount"), B("📅 Tanggal", callback_data=f"td:{tx_id}"),
                 B("📝 Catatan", callback_data=f"te:{tx_id}:note")])
    last = [B("🗑 Hapus", callback_data=f"tx:{tx_id}")]
    if db.item_count(tx_id):
        last.insert(0, B("🧾 Rincian", callback_data=f"ti:{tx_id}"))
    rows.append(last)
    return K(rows)


def cat_kb(uid: int, type_: str, prefix: str) -> K:
    cats = db.categories(uid, type_)
    rows, row = [], []
    for c in cats:
        row.append(B(f"{c['icon']} {c['name']}"[:30], callback_data=f"{prefix}:{c['id']}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return K(rows)


def acc_kb(uid: int, prefix: str) -> K:
    accs = db.accounts(uid)
    rows = [[B(a["name"], callback_data=f"{prefix}:{a['id']}") for a in accs[i:i + 3]] for i in range(0, len(accs), 3)]
    return K(rows)


def date_kb(prefix: str) -> K:
    t = today()
    opts = [("Hari ini", t), ("Kemarin", t - timedelta(days=1)), ("2 hari lalu", t - timedelta(days=2)),
            ("3 hari lalu", t - timedelta(days=3))]
    rows = [[B(f"{lbl} ({d:%d/%m})", callback_data=f"{prefix}:{d.isoformat()}")] for lbl, d in opts]
    rows.append([B("⌨️ Ketik tanggal lain", callback_data=f"{prefix}:ketik")])
    return K(rows)


def far_date_note(d: date) -> str:
    """Peringatan bila tanggal hasil baca jauh dari hari ini (salah baca tahun/bulan sering terjadi)."""
    t = today()
    if (t - d).days > 45 or d.year != t.year and (t - d).days > 7:
        return (f"⚠️ Tanggal terbaca {d:%d/%m/%Y} — jauh dari hari ini. Pastikan benar (tombol 📅 Tanggal), "
                "kalau tidak transaksi masuk ke bulan/tahun lain.")
    return ""


def other_month_note(d: date) -> str:
    t = today()
    if (d.year, d.month) != (t.year, t.month):
        return (f"\n\nℹ️ Tersimpan di <b>{NAMA_BULAN[d.month]} {d.year}</b>, jadi tidak tampil di daftar & laporan "
                "bulan ini. Salah tanggal? Tekan ✏️ lalu ubah tanggalnya.")
    return ""


async def after_save(update: Update, uid: int, tx_id: int, low_conf: bool = False, quiet: bool = False):
    t = db.get_tx(tx_id, uid)
    text = tx_card(t)
    if t["type"] == "expense":
        alert = reports.budget_alert(db, uid, t["category_id"], date.fromisoformat(t["date"]))
        if alert:
            text += "\n\n" + alert
    if t["type"] != "transfer" and t["account_id"]:
        text += f"\n\n👛 Saldo {esc(t['acc_name'])}: {rupiah(db.balance(t['account_id']))}"
    text += other_month_note(date.fromisoformat(t["date"]))
    if low_conf:
        text += "\n\n❔ Kategori belum yakin, pilih yang benar (bot akan mengingatnya):"
        await reply(update, text, cat_kb(uid, t["type"], f"tcs:{tx_id}"))
    elif not quiet:
        await reply(update, text, tx_kb(tx_id, t["type"]))


# ====================================================================== commands
@guard
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    name = esc(update.effective_user.first_name or "")
    await reply(update,
                f"Halo {name}! 👋 Saya asisten keuangan pribadi Anda.\n\n"
                "Ketik transaksi seperti <code>makan siang 25rb</code>, atau kirim <b>foto struk / bukti transfer / "
                "PDF invoice</b> dan saya akan mencatatnya otomatis.\n\n"
                "Langkah awal yang disarankan:\n"
                "1️⃣ Tambah dompet: <code>/dompet tambah BCA bank 2jt</code>\n"
                "2️⃣ Atur budget: <code>/budget total 5jt</code>\n"
                "3️⃣ Ketik /bantuan untuk semua fitur.", MAIN_KB)


@guard
async def cmd_help(update: Update, ctx):
    await reply(update, HELP, MAIN_KB)


@guard
async def cmd_tanya(update: Update, ctx):
    from . import ask
    text = " ".join(_args(ctx)).strip()
    if not text:
        return await reply(update, "❓ <b>Tanya keuangan</b> — ketik langsung di chat (atau lewat pesan suara), mis.:\n"
                                   "• <code>berapa habis buat kopi bulan ini?</code>\n"
                                   "• <code>pengeluaran istri minggu ini?</code>\n"
                                   "• <code>transaksi terbesar november</code>\n"
                                   "• <code>kategori paling boros bulan lalu?</code>\n"
                                   "• <code>rata-rata belanja per hari bulan ini?</code>\n"
                                   "• <code>berapa kali beli bensin bulan ini?</code>\n"
                                   "• <code>berapa hemat tahun ini?</code> · <code>saldo gopay?</code> · <code>sisa budget makan?</code>")
    await reply(update, ask.answer(db, _uid(update), update.effective_user.id, text))


@guard
async def cmd_saldo(update: Update, ctx):
    await reply(update, reports.balance_text(db, _uid(update)))


def _period_kb(prefix: str) -> K:
    return K([[B("Hari ini", callback_data=f"{prefix}:hari"), B("Minggu ini", callback_data=f"{prefix}:minggu"),
               B("Bulan ini", callback_data=f"{prefix}:bulan")],
              [B("Bulan lalu", callback_data=f"{prefix}:bulanlalu"), B("Tahun ini", callback_data=f"{prefix}:tahun")]])


@guard
async def cmd_laporan(update: Update, ctx):
    uid = _uid(update)
    p = (_args(ctx) or ["bulan"])[0]
    s, e, label = period_range(p)
    await reply(update, reports.summary_text(db, uid, s, e, label), _period_kb("rp"))


@guard
async def cmd_grafik(update: Update, ctx):
    uid = _uid(update)
    p = (_args(ctx) or ["bulan"])[0]
    await send_charts(update, uid, p)


async def send_charts(update: Update, uid: int, p: str):
    s, e, label = period_range(p)
    msg = update.effective_message
    await msg.chat.send_action("upload_photo")
    imgs = await asyncio.to_thread(lambda: [
        reports.chart_category(db, uid, s, e, label),
        reports.chart_daily(db, uid, s, e, label) if (e - s).days >= 6 else None,
        reports.chart_trend(db, uid, 6),
    ])
    sent = False
    for img in imgs:
        if img:
            await msg.reply_photo(img)
            sent = True
    if not sent:
        await reply(update, "Belum ada data untuk dibuat grafik.")


@guard
async def cmd_insight(update: Update, ctx):
    await reply(update, reports.insights(db, _uid(update)))


@guard
async def cmd_riwayat(update: Update, ctx):
    await send_history(update, _uid(update), 0)


async def send_history(update: Update, uid: int, page: int, search: str | None = None, edit=False):
    per = 15
    rows = db.list_tx(uid, limit=per + 1, offset=page * per, search=search)
    has_more = len(rows) > per
    rows = rows[:per]
    if not rows:
        text = "Tidak ada transaksi." if not search else f"Tidak ditemukan transaksi untuk “{esc(search)}”."
        return await reply(update, text)
    head = f"🔎 Hasil “{esc(search)}”" if search else "📜 <b>Riwayat transaksi</b>"
    lines = [head, ""]
    cur = None
    for t in rows:
        if t["date"] != cur:
            cur = t["date"]
            dd = date.fromisoformat(cur)
            lines.append(f"<b>{HARI[dd.weekday()]}, {dd:%d/%m/%Y}</b>")
        sign = "+" if t["type"] == "income" else "−" if t["type"] == "expense" else "⇄"
        icon = t["cat_icon"] or "🔁"
        lines.append(f"<code>#{t['id']:<4}</code> {icon} {sign}{rupiah(t['amount'])} "
                     f"· {esc((t['note'] or t['cat_name'] or '')[:28])}")
    if search:
        tot_e = sum(t["amount"] for t in rows if t["type"] == "expense")
        lines.append(f"\nΣ pengeluaran di daftar ini: {rupiah(tot_e)}")
    lines.append("\nKetik <code>#ID</code> (mis. <code>#21</code>) untuk membuka, <code>/hapus ID</code> untuk menghapus, atau tap tombol.")
    nav = []
    key = (search or "")[:20]
    if page > 0:
        nav.append(B("⬅️ Baru", callback_data=f"hp:{page - 1}:{key}"))
    if has_more:
        nav.append(B("Lama ➡️", callback_data=f"hp:{page + 1}:{key}"))
    detail = [B(f"#{t['id']}", callback_data=f"tv:{t['id']}") for t in rows[:10]]
    kb = K([detail[:5], detail[5:10], nav] if nav else [detail[:5], detail[5:10]])
    text = "\n".join(lines)
    if edit and update.callback_query:
        await update.callback_query.edit_message_text(text, parse_mode=HTML, reply_markup=kb)
    else:
        await reply(update, text, kb)


@guard
async def cmd_cari(update: Update, ctx):
    q = " ".join(_args(ctx)).strip()
    if not q:
        return await reply(update, "Contoh: <code>/cari kopi</code>")
    await send_history(update, _uid(update), 0, search=q)


async def show_tx_ids(update: Update, uid: int, ids: list[int]):
    missing = []
    for tx_id in ids[:10]:
        t = db.get_tx(tx_id, uid)
        if not t:
            missing.append(f"#{tx_id}")
            continue
        await reply(update, tx_card(t) + other_month_note(date.fromisoformat(t["date"])), tx_kb(tx_id, t["type"]))
    if missing:
        await reply(update, f"Transaksi {', '.join(missing)} tidak ditemukan (mungkin sudah dihapus).")


@guard
async def cmd_tx(update: Update, ctx):
    ids = [int(x) for x in re.findall(r"\d+", " ".join(_args(ctx)))]
    if not ids:
        last = db.last_tx(_uid(update))
        if not last:
            return await reply(update, "Belum ada transaksi.")
        ids = [last["id"]]
    await show_tx_ids(update, _uid(update), ids)


@guard
async def cmd_hapus(update: Update, ctx):
    uid = _uid(update)
    a = _args(ctx)
    if a and a[0].lstrip("#").isdigit():
        tx_id = int(a[0].lstrip("#"))
    else:
        last = db.last_tx(uid)
        if not last:
            return await reply(update, "Belum ada transaksi.")
        tx_id = last["id"]
    t = db.get_tx(tx_id, uid)
    if not t:
        return await reply(update, "Transaksi tidak ditemukan.")
    await reply(update, tx_card(t) + "\n\nHapus transaksi ini?",
                K([[B("🗑 Ya, hapus", callback_data=f"tX:{tx_id}"), B("Batal", callback_data="noop")]]))


@guard
async def cmd_undo(update: Update, ctx):
    uid = _uid(update)
    last = db.last_tx(uid)
    if not last:
        return await reply(update, "Belum ada transaksi.")
    t = db.get_tx(last["id"], uid)
    db.delete_tx(last["id"], uid)
    await reply(update, f"↩️ Dihapus: #{t['id']} {esc(t['note'])} {rupiah(t['amount'])}")


# ---------------------------------------------------------------- dompet
KINDS = {"tunai": "cash", "cash": "cash", "bank": "bank", "rekening": "bank", "ewallet": "ewallet",
         "e-wallet": "ewallet", "dompetdigital": "ewallet", "kartukredit": "credit", "kredit": "credit", "cc": "credit"}


@guard
async def cmd_dompet(update: Update, ctx):
    uid = _uid(update)
    a = _args(ctx)
    if not a:
        return await reply(update, reports.balance_text(db, uid) +
                           "\n\n<code>/dompet tambah NAMA [bank|ewallet|tunai|kredit] [saldo awal]</code>\n"
                           "<code>/dompet default NAMA</code> · <code>/dompet koreksi NAMA saldo</code> · "
                           "<code>/dompet hapus NAMA</code>")
    sub = a[0].lower()
    if sub in ("tambah", "add", "baru"):
        if len(a) < 2:
            return await reply(update, "Contoh: <code>/dompet tambah BCA bank 2jt</code>")
        name = a[1]
        kind = "bank"
        rest = a[2:]
        if rest and rest[0].lower() in KINDS:
            kind = KINDS[rest[0].lower()]
            rest = rest[1:]
        elif name.lower() in ("dana", "ovo", "gopay", "shopeepay", "linkaja"):
            kind = "ewallet"
        initial, _ = parse_amount(" ".join(rest) + " ") if rest else (0, None)
        if rest and rest[0] in ("0", "nol"):
            initial = 0
        db.add_account(uid, name, kind, initial or 0)
        return await reply(update, f"✅ Dompet <b>{esc(name)}</b> ditambahkan (saldo awal {rupiah(initial or 0)}).")
    if sub == "default" and len(a) > 1:
        acc = db.account_by_name(uid, a[1])
        if not acc:
            return await reply(update, "Dompet tidak ditemukan.")
        db.set_default_account(uid, acc["id"])
        return await reply(update, f"⭐ Dompet default sekarang <b>{esc(acc['name'])}</b>.")
    if sub in ("hapus", "arsip") and len(a) > 1:
        acc = db.account_by_name(uid, a[1])
        if not acc:
            return await reply(update, "Dompet tidak ditemukan.")
        db.archive_account(acc["id"])
        return await reply(update, f"🗄 Dompet <b>{esc(acc['name'])}</b> diarsipkan (riwayat tetap tersimpan).")
    if sub in ("koreksi", "sesuaikan", "set") and len(a) > 2:
        acc = db.account_by_name(uid, a[1])
        target, _ = parse_amount(" ".join(a[2:]))
        if not acc or target is None:
            return await reply(update, "Contoh: <code>/dompet koreksi BCA 1.750.000</code>")
        cur = db.balance(acc["id"])
        diff = target - cur
        if abs(diff) < 1:
            return await reply(update, "Saldo sudah sesuai 👍")
        db.run("UPDATE accounts SET initial_balance=initial_balance+? WHERE id=?", (diff, acc["id"]))
        return await reply(update, f"🔧 Saldo {esc(acc['name'])} disesuaikan {rupiah(diff, sign=True)} → "
                                   f"<b>{rupiah(target)}</b>")
    await reply(update, "Perintah tidak dikenal. Ketik /dompet untuk bantuan.")


# ---------------------------------------------------------------- budget
@guard
async def cmd_budget(update: Update, ctx):
    uid = _uid(update)
    a = _args(ctx)
    if not a:
        return await reply(update, reports.budget_text(db, uid))
    if a[0].lower() == "hapus" and len(a) > 1:
        if a[1].lower() == "total":
            db.delete_budget(uid, None)
            return await reply(update, "Budget total dihapus.")
        cat = db.category_by_name(uid, " ".join(a[1:]), "expense")
        if not cat:
            return await reply(update, "Kategori tidak ditemukan.")
        db.delete_budget(uid, cat["id"])
        return await reply(update, f"Budget {esc(cat['name'])} dihapus.")
    text = " ".join(a)
    amount, span = parse_amount(text)
    if not amount:
        return await reply(update, "Contoh: <code>/budget makan 1,5jt</code> atau <code>/budget total 6jt</code>")
    name = (text[: span[0]] + text[span[1]:]).strip()
    if name.lower() in ("total", "semua", "all", ""):
        db.set_budget(uid, None, amount)
        return await reply(update, f"🎯 Budget TOTAL bulanan: <b>{rupiah(amount)}</b>\n\n" + reports.budget_text(db, uid))
    cat = db.category_by_name(uid, name, "expense")
    if not cat:
        return await reply(update, f"Kategori “{esc(name)}” tidak ditemukan. Lihat /kategori")
    db.set_budget(uid, cat["id"], amount)
    await reply(update, f"🎯 Budget {cat['icon']} <b>{esc(cat['name'])}</b>: {rupiah(amount)}/bulan\n\n" +
                reports.budget_text(db, uid))


# ---------------------------------------------------------------- kategori
@guard
async def cmd_kategori(update: Update, ctx):
    uid = _uid(update)
    a = _args(ctx)
    if a and a[0].lower() == "tambah" and len(a) > 1:
        name = a[1]
        type_ = "income" if len(a) > 2 and a[2].lower() in ("pemasukan", "income", "masuk") else "expense"
        icon = a[3] if len(a) > 3 else ("💰" if type_ == "income" else "📦")
        db.add_category(uid, name, type_, icon)
        return await reply(update, f"✅ Kategori {icon} <b>{esc(name)}</b> ({'pemasukan' if type_ == 'income' else 'pengeluaran'}) dibuat.\n"
                                   f"Tambah kata kunci: <code>/kategori kata {esc(name)} kata1,kata2</code>")
    if a and a[0].lower() in ("kata", "keyword") and len(a) > 2:
        cat = db.category_by_name(uid, a[1])
        if not cat:
            return await reply(update, "Kategori tidak ditemukan.")
        words = " ".join(a[2:]).split(",")
        db.add_keywords(cat["id"], words)
        return await reply(update, f"🔑 Kata kunci ditambahkan ke {cat['icon']} {esc(cat['name'])}: {esc(', '.join(words))}")
    lines = ["🏷 <b>Kategori</b>", "", "<b>Pengeluaran</b>"]
    lines += [f"{c['icon']} {esc(c['name'])}" for c in db.categories(uid, "expense")]
    lines += ["", "<b>Pemasukan</b>"]
    lines += [f"{c['icon']} {esc(c['name'])}" for c in db.categories(uid, "income")]
    learned = db.learned(uid)
    if learned:
        lines += ["", f"🧠 Pola yang sudah dipelajari: {len(learned)}"]
    lines += ["", "<code>/kategori tambah Nama [pengeluaran|pemasukan] [ikon]</code>",
              "<code>/kategori kata Nama kata1,kata2</code>"]
    await reply(update, "\n".join(lines))


# ---------------------------------------------------------------- target tabungan
@guard
async def cmd_target(update: Update, ctx):
    uid = _uid(update)
    a = _args(ctx)
    if a and a[0].lower() in ("tambah", "baru") and len(a) > 2:
        text = " ".join(a[1:])
        d, text = parse_date_text(text)
        amount, span = parse_amount(text)
        if not amount:
            return await reply(update, "Contoh: <code>/target tambah Laptop 12jt 31/12/2027</code>")
        name = (text[: span[0]] + text[span[1]:]).strip() or "Target"
        gid = db.add_goal(uid, name, amount, d)
        return await reply(update, f"🏁 Target <b>{esc(name)}</b> #{gid} dibuat: {rupiah(amount)}"
                                   + (f" sebelum {d:%d/%m/%Y}" if d else ""))
    if a and a[0].lower() in ("isi", "setor", "nabung") and len(a) > 2 and a[1].isdigit():
        g = db.goal(int(a[1]), uid)
        amount, _ = parse_amount(" ".join(a[2:]))
        if not g or not amount:
            return await reply(update, "Contoh: <code>/target isi 1 500rb</code>")
        db.goal_add(g["id"], amount)
        g = db.goal(g["id"], uid)
        done = " 🎉 TERCAPAI!" if g["done"] else ""
        return await reply(update, f"💪 +{rupiah(amount)} ke <b>{esc(g['name'])}</b>: "
                                   f"{rupiah(g['saved'])}/{rupiah(g['target'])}{done}")
    if a and a[0].lower() == "hapus" and len(a) > 1 and a[1].isdigit():
        db.delete_goal(int(a[1]), uid)
        return await reply(update, "Target dihapus.")
    goals = db.goals(uid)
    if not goals:
        return await reply(update, "Belum ada target.\n<code>/target tambah Dana Darurat 20jt 31/12/2027</code>")
    lines = ["🏁 <b>Target Tabungan</b>", ""]
    for g in goals:
        ratio = g["saved"] / g["target"] if g["target"] else 0
        lines.append(f"<b>#{g['id']} {esc(g['name'])}</b>")
        lines.append(f"{progress_bar(ratio, 12)} {ratio * 100:.0f}%")
        lines.append(f"{rupiah(g['saved'])} / {rupiah(g['target'])}")
        if g["deadline"]:
            dl = date.fromisoformat(g["deadline"])
            months = max(1, (dl.year - today().year) * 12 + dl.month - today().month)
            need = max(0, g["target"] - g["saved"])
            lines.append(f"Tenggat {dl:%d/%m/%Y} · perlu ±{rupiah(need / months)}/bulan")
        lines.append("")
    lines.append("<code>/target isi ID nominal</code> untuk menambah tabungan")
    await reply(update, "\n".join(lines))


# ---------------------------------------------------------------- hutang / piutang
async def _debt_add(update: Update, ctx, kind: str):
    uid = _uid(update)
    a = _args(ctx)
    if not a:
        return await send_debts(update, uid)
    text = " ".join(a)
    due, text = parse_date_text(text)
    amount, span = parse_amount(text)
    if not amount:
        return await reply(update, f"Contoh: <code>/{kind} Budi 500rb tgl 30/12 beli ban</code>")
    before = text[: span[0]].strip()
    after = text[span[1]:].strip()
    if before:
        person, note = before, after
    elif after:
        person, note = after.split()[0], " ".join(after.split()[1:])
    else:
        person, note = "?", ""
    did = db.add_debt(uid, kind, person, amount, note, due)
    arah = "Anda berhutang ke" if kind == "hutang" else "Piutang (dipinjam oleh)"
    await reply(update, f"🤝 {arah} <b>{esc(person)}</b>: {rupiah(amount)} (#{did})"
                        + (f"\nJatuh tempo {due:%d/%m/%Y}" if due else "")
                        + "\nCatat pelunasan: <code>/bayar ID nominal</code>")


@guard
async def cmd_hutang(update: Update, ctx):
    await _debt_add(update, ctx, "hutang")


@guard
async def cmd_piutang(update: Update, ctx):
    await _debt_add(update, ctx, "piutang")


async def send_debts(update: Update, uid: int):
    ds = db.debts(uid)
    if not ds:
        return await reply(update, "Tidak ada hutang/piutang aktif 🎉\n"
                                   "<code>/hutang Budi 500rb</code> · <code>/piutang Andi 200rb</code>")
    lines = ["🤝 <b>Hutang & Piutang</b>"]
    for kind, title in (("hutang", "🔻 Saya berhutang"), ("piutang", "🔺 Orang berhutang ke saya")):
        items = [d for d in ds if d["kind"] == kind]
        if not items:
            continue
        lines += ["", f"<b>{title}</b>"]
        total = 0
        for d in items:
            sisa = d["amount"] - d["paid"]
            total += sisa
            due = ""
            if d["due"]:
                dd = date.fromisoformat(d["due"])
                late = " ⚠️ lewat tempo" if dd < today() else ""
                due = f" · tempo {dd:%d/%m}{late}"
            lines.append(f"#{d['id']} {esc(d['person'])}: <b>{rupiah(sisa)}</b>{due}"
                         + (f"\n   <i>{esc(d['note'])}</i>" if d["note"] else ""))
        lines.append(f"Σ {rupiah(total)}")
    lines.append("\n<code>/bayar ID nominal [@dompet]</code> untuk mencatat pelunasan")
    await reply(update, "\n".join(lines))


@guard
async def cmd_bayar(update: Update, ctx):
    uid = _uid(update)
    a = _args(ctx)
    if len(a) < 1 or not a[0].lstrip("#").isdigit():
        return await reply(update, "Contoh: <code>/bayar 3 100rb @bca</code> (tanpa nominal = lunas)")
    d = db.debt(int(a[0].lstrip("#")), uid)
    if not d:
        return await reply(update, "Data hutang/piutang tidak ditemukan.")
    rest = " ".join(a[1:])
    acc = None
    m = re.search(r"@([\w.-]+)", rest)
    if m:
        acc = db.account_by_name(uid, m.group(1))
        rest = rest.replace(m.group(0), "")
    acc = acc or db.default_account(uid)
    amount, _ = parse_amount(rest)
    sisa = d["amount"] - d["paid"]
    amount = min(amount or sisa, sisa)
    db.pay_debt(d["id"], amount)
    type_ = "expense" if d["kind"] == "hutang" else "income"
    cat = db.category_by_name(uid, "Hutang & Piutang", type_)
    if not cat:
        db.add_category(uid, "Hutang & Piutang", type_, "🤝", "hutang,piutang,pinjam,pinjaman")
        cat = db.category_by_name(uid, "Hutang & Piutang", type_)
    note = f"{'Bayar hutang ke' if type_ == 'expense' else 'Terima piutang dari'} {d['person']}"
    tx_id = db.add_tx(uid, type_, amount, category_id=cat["id"], account_id=acc["id"], note=note,
                      merchant=d["person"], source="debt")
    d = db.debt(d["id"], uid)
    status = "✅ LUNAS" if d["settled"] else f"sisa {rupiah(d['amount'] - d['paid'])}"
    await reply(update, f"{note}: {rupiah(amount)} — {status}")
    await after_save(update, uid, tx_id)


# ---------------------------------------------------------------- transaksi rutin
FREQS = {"harian": "harian", "mingguan": "mingguan", "bulanan": "bulanan", "tahunan": "tahunan",
         "daily": "harian", "weekly": "mingguan", "monthly": "bulanan", "yearly": "tahunan"}


@guard
async def cmd_rutin(update: Update, ctx):
    uid = _uid(update)
    a = _args(ctx)
    if a and a[0].lower() == "hapus" and len(a) > 1 and a[1].isdigit():
        db.delete_recurring(int(a[1]), uid)
        return await reply(update, "Transaksi rutin dihentikan.")
    if a and a[0].lower() == "tambah" and len(a) > 2:
        freq = FREQS.get(a[1].lower())
        if not freq:
            return await reply(update, "Frekuensi: harian | mingguan | bulanan | tahunan")
        rest = a[2:]
        t = today()
        start = t
        if freq == "bulanan" and rest and rest[0].isdigit() and int(rest[0]) <= 31 and len(rest) > 1:
            day = int(rest.pop(0))
            import calendar
            day_ok = min(day, calendar.monthrange(t.year, t.month)[1])
            start = date(t.year, t.month, day_ok)
            if start < t:
                start = next_occurrence(start, "bulanan")
        parsed = parse_message(db, uid, " ".join(rest))
        if not parsed:
            return await reply(update, "Contoh: <code>/rutin tambah bulanan 25 1,5jt sewa kos @bca</code>")
        p = parsed[0]
        rid = db.add_recurring(uid, p.type, p.amount, p.category_id, p.account_id, p.note, freq, start)
        return await reply(update, f"🔁 Rutin #{rid}: {esc(p.note)} {rupiah(p.amount)} ({freq}), "
                                   f"mulai {start:%d/%m/%Y}. Akan dicatat otomatis.")
    rs = db.recurring(uid)
    if not rs:
        return await reply(update, "Belum ada transaksi rutin.\n"
                                   "<code>/rutin tambah bulanan 25 1,5jt sewa kos @bca</code>\n"
                                   "<code>/rutin tambah bulanan 1 +7jt gaji @bca</code>\n"
                                   "<code>/rutin tambah mingguan 50rb uang saku anak</code>")
    lines = ["🔁 <b>Transaksi Rutin</b>", ""]
    for r in rs:
        sign = "+" if r["type"] == "income" else "−"
        lines.append(f"#{r['id']} {r['cat_icon'] or ''} {esc(r['note'])} {sign}{rupiah(r['amount'])} · {r['freq']} · "
                     f"berikutnya {date.fromisoformat(r['next_date']):%d/%m/%Y}")
    lines.append("\n<code>/rutin hapus ID</code>")
    await reply(update, "\n".join(lines))


# ---------------------------------------------------------------- export / backup
@guard
async def cmd_export(update: Update, ctx):
    uid = _uid(update)
    p = (_args(ctx) or ["tahun"])[0]
    s, e, label = period_range(p)
    data = await asyncio.to_thread(export_excel, db, uid, s, e)
    fname = f"Keuangan_{s:%Y%m%d}-{e:%Y%m%d}.xlsx"
    await update.effective_message.reply_document(InputFile(io.BytesIO(data), filename=fname),
                                                  caption=f"📗 Laporan {label}\nSheet pertama berisi Dashboard (ringkasan, grafik, budget); "
                                                          "rincian ada di sheet Transaksi.")


@guard
async def cmd_csv(update: Update, ctx):
    uid = _uid(update)
    p = (_args(ctx) or ["tahun"])[0]
    s, e, label = period_range(p)
    data = export_csv(db, uid, s, e)
    await update.effective_message.reply_document(InputFile(io.BytesIO(data), filename=f"transaksi_{s:%Y%m%d}.csv"),
                                                  caption=f"CSV {label}")


@guard
async def cmd_backup(update: Update, ctx):
    import sqlite3
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
        dst = sqlite3.connect(tmp.name)
        db.conn.backup(dst)
        dst.close()
        data = open(tmp.name, "rb").read()
    await update.effective_message.reply_document(
        InputFile(io.BytesIO(data), filename=f"backup_keuangan_{today():%Y%m%d}.db"),
        caption="💾 Backup database (berisi data semua pengguna bot ini). Simpan di tempat aman.")


@guard
async def cmd_pengingat(update: Update, ctx):
    uid = _uid(update)
    a = _args(ctx)
    on = not (a and a[0].lower() in ("off", "mati", "0"))
    db.set_reminder(uid, on)
    await reply(update, f"🔔 Pengingat harian {'aktif' if on else 'dimatikan'} (jam {config.DAILY_REMINDER}).")


@guard
async def cmd_dashboard(update: Update, ctx):
    from . import web

    links = web.urls()
    if not links:
        return await reply(update, "Dashboard web belum aktif. Pastikan WEB_ENABLED=1 di file .env lalu jalankan ulang bot.")
    lines = ["🖥 <b>Dashboard web</b>", "", f"Di komputer yang menjalankan bot:\n{links[0]}"]
    if len(links) > 1:
        lines.append(f"\nDari HP/laptop lain di WiFi yang sama:\n{links[1]}")
        if config.WEB_PIN:
            lines.append("(masuk dengan PIN dashboard)")
    else:
        lines.append("\nIngin membuka dari HP? Di file .env isi <code>WEB_HOST=0.0.0.0</code> dan "
                     "<code>WEB_PIN=angka_rahasia</code>, lalu jalankan ulang bot.")
    await reply(update, "\n".join(lines))


@guard
async def cmd_versi(update: Update, ctx):
    upd_log = config.DB_PATH.parent / "update.log"
    last = ""
    if upd_log.exists():
        lines = [ln for ln in upd_log.read_text(errors="ignore").splitlines() if ln.strip()]
        last = "\n".join(lines[-3:])
    await reply(update, f"🏷 Versi aplikasi: <b>{esc(config.app_version())}</b>"
                        + (f"\n\nRiwayat update terakhir:\n<pre>{esc(last)}</pre>" if last else "")
                        + "\n\n<code>/update</code> untuk memeriksa pembaruan sekarang (khusus di VPS).")


@guard
async def cmd_update(update: Update, ctx):
    """Minta updater di VPS memeriksa pembaruan sekarang (dipantau oleh systemd path unit)."""
    flag = config.DB_PATH.parent / "update.request"
    import os as _os

    if _os.getenv("FINANCEBOT_ENV"):  # bot tambahan: diperbarui bersama bot utama
        return await reply(update, "🔄 Bot ini diperbarui otomatis bersama bot utama (cek tiap 15 menit).\n"
                                   f"Versi sekarang: {config.app_version()}")

    if not _os.path.exists("/etc/systemd/system/financebot-update.path"):
        return await reply(update, "Auto-update hanya tersedia bila bot dipasang di VPS dengan setup_vps.sh.\n"
                                   "Di Windows, update dengan mengekstrak zip versi baru lalu menjalankan ulang bot.")
    flag.write_text(str(update.effective_chat.id))
    await reply(update, "🔄 Memeriksa pembaruan… Anda akan mendapat pesan bila ada versi baru yang terpasang "
                        "(bot akan menyala ulang ±30 detik).")


# ====================================================================== text input
MENU_MAP = {
    "✍️ catat": "catat", "📷 scan": "scan", "☰ menu": "menu",
    "📊 laporan": "laporan", "👛 saldo": "saldo", "📜 riwayat": "riwayat", "🎯 budget": "budget",
    "📈 grafik": "grafik", "🔍 insight": "insight", "🏁 target": "target", "🤝 hutang": "hutang", "❓ bantuan": "bantuan",
}
QUICK_TYPE_LABEL = {"expense": "💸 pengeluaran", "income": "💰 pemasukan", "transfer": "🔁 pindah dana"}


@guard
async def on_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = _uid(update)
    text = update.effective_message.text.strip()

    # tombol menu
    key = MENU_MAP.get(text.lower())
    if key == "catat":
        return await reply(update, CATAT_TEXT, CATAT_KB)
    if key == "scan":
        return await reply(update, SCAN_TEXT)
    if key == "menu":
        return await reply(update, "☰ <b>Menu lainnya</b>", more_menu_kb())
    if key:
        ctx.args = []
        return await {"laporan": cmd_laporan, "saldo": cmd_saldo, "riwayat": cmd_riwayat, "budget": cmd_budget,
                      "grafik": cmd_grafik, "insight": cmd_insight, "target": cmd_target,
                      "hutang": cmd_hutang, "bantuan": cmd_help}[key].__wrapped__(update, ctx)

    # sedang menunggu input edit
    awaiting = ctx.user_data.pop("await", None)
    if awaiting:
        return await handle_await(update, ctx, awaiting, text)

    # "#21" / "#21 #22 23" -> buka kartu transaksi tersebut
    if re.fullmatch(r"\s*#\d+(?:[\s,]+#?\d+)*\s*", text):
        return await show_tx_ids(update, _uid(update), [int(x) for x in re.findall(r"\d+", text)])

    # pertanyaan ("berapa habis buat kopi bulan ini?") -> jawab, bukan dicatat
    if not ctx.user_data.get("quick_type"):
        from . import ask
        if ask.is_question(text, has_amount=parse_amount(text)[0] is not None):
            return await reply(update, ask.answer(db, uid, update.effective_user.id, text))
    forced = ctx.user_data.pop("quick_type", None)
    parsed = parse_input(uid, text, forced)
    if not parsed:
        return await reply(update, "🤔 Saya tidak menemukan nominal. Contoh: <code>makan siang 25rb</code>\n"
                                   "Atau kirim foto struk, atau <b>tanya</b> mis. <code>berapa habis buat kopi bulan ini?</code>\n"
                                   "Ketik /bantuan untuk panduan.")
    await save_parsed(update, uid, parsed)


def parse_input(uid: int, text: str, forced: str | None = None) -> list:
    """Teks bebas -> daftar transaksi. forced: jenis yang dipilih dari tombol ✍️ Catat."""
    if forced == "transfer" and not re.match(r"^\s*(tf|transfer|pindah)\b", text, re.I):
        text = "tf " + text
    parsed = parse_message(db, uid, text)
    if forced in ("expense", "income"):
        for p in parsed:
            if p.type != forced and p.type != "transfer":
                p.type = forced
                cat = categorize(db, uid, p.note, forced)[0]
                p.category_id, p.category_name, p.category_icon = cat["id"], cat["name"], cat["icon"]
    return parsed


def parsed_line(p) -> str:
    sign = "+" if p.type == "income" else "−" if p.type == "expense" else "⇄"
    tgl = "" if p.date == today() else f"{p.date:%d/%m/%y} · "
    where = (f"{esc(p.account_name)} → {esc(p.to_account_name)}" if p.type == "transfer"
             else esc(p.category_name) + (f" · {esc(p.account_name)}" if p.account_name else ""))
    return f"{p.category_icon} {tgl}{esc(p.note)} {sign}{rupiah(p.amount)} · {where}"


async def save_parsed(update: Update, uid: int, parsed: list):
    for p in parsed:
        tx_id = db.add_tx(uid, p.type, p.amount, category_id=p.category_id, account_id=p.account_id,
                          to_account_id=p.to_account_id, date_=p.date,
                          note=p.note + (" " + " ".join(f"#{t}" for t in p.tags) if p.tags else ""))
        if len(parsed) == 1:
            await after_save(update, uid, tx_id, low_conf=p.confidence < 0.4 and p.type != "transfer")
    if len(parsed) > 1:
        tot_e = sum(p.amount for p in parsed if p.type == "expense")
        tot_i = sum(p.amount for p in parsed if p.type == "income")
        lines = [f"✅ <b>{len(parsed)} transaksi tercatat</b>", ""]
        lines += [parsed_line(p) for p in parsed]
        lines.append(f"\nΣ keluar {rupiah(tot_e)} · masuk {rupiah(tot_i)}")
        lines.append("Edit lewat /riwayat bila perlu.")
        await reply(update, "\n".join(lines))


# ====================================================================== pesan suara
VOICE_MAX_SEC = 180
_SPOKEN_ACC_RX = re.compile(r"\b(?:pakai|pake|pakek|via|lewat|dari|ke|di|dengan|dgn)\s+([A-Za-z][\w-]{2,})\b", re.I)


def spoken_accounts(uid: int, line: str) -> str:
    """"... pakai gopay" / "... dari BCA" -> "@GoPay" bila namanya persis nama dompet (bukan transfer)."""
    if re.match(r"^\s*(tf|transfer|pindah|pindahkan|mutasi|topup|top up|isi)\b", line, re.I) or "@" in line:
        return line
    names = {}
    for a in db.accounts(uid):
        n = a["name"].lower()
        names.setdefault(n, a["name"])
        names.setdefault(n.split()[0], a["name"])

    def sub(m):
        acc = names.get(m.group(1).lower())
        return f"@{acc.replace(' ', '_')}" if acc else m.group(0)
    return _SPOKEN_ACC_RX.sub(sub, line, count=1)


def voice_card(heard: str, parsed: list) -> str:
    head = f"🎙️ <b>Saya dengar:</b>\n<i>“{esc(heard[:600])}”</i>\n\n"
    if not parsed:
        return head + ("🤔 Belum ada <b>nominal</b> yang terdengar. Ulangi dengan menyebut jumlahnya, mis. "
                       "<i>“makan siang dua puluh lima ribu”</i>, atau tekan ✏️ untuk mengetik.")
    lines = [head + (f"<b>{len(parsed)} transaksi</b> akan dicatat:" if len(parsed) > 1 else "Akan dicatat:")]
    lines += [parsed_line(p) for p in parsed]
    lines.append("\nBenar? Tekan <b>Simpan</b>. Kategori/dompet tetap bisa diubah setelahnya.")
    return "\n".join(lines)


@guard
async def on_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    from . import spoken, stt

    msg = update.effective_message
    media = msg.voice or msg.audio or msg.video_note
    if not media:
        return
    if (getattr(media, "duration", 0) or 0) > VOICE_MAX_SEC:
        return await reply(update, f"🎙️ Pesan suara terlalu panjang (maks {VOICE_MAX_SEC // 60} menit). "
                                   "Pecah menjadi beberapa pesan ya.")
    if (media.file_size or 0) > 15 * 1024 * 1024:
        return await reply(update, "🎙️ File audio terlalu besar (maks 15MB).")
    status = await reply(update, "🎙️ Mendengarkan…")
    await msg.chat.send_action("typing")
    data = bytes(await (await media.get_file()).download_as_bytearray())
    try:
        res = await asyncio.to_thread(stt.transcribe, data)
    except stt.SttUnavailable:
        return await status.edit_text(
            "🎙️ Fitur pesan suara belum aktif di server.\n"
            "Aktifkan sekali saja di VPS: <code>sudo financebot suara</code>", parse_mode=HTML)
    except stt.SttError as e:
        return await status.edit_text(f"🎙️ Suara tidak bisa dibaca: {esc(str(e))}", parse_mode=HTML)
    heard = (res.get("text") or "").strip()
    if not heard:
        return await status.edit_text("🎙️ Tidak ada ucapan yang terdengar. Coba lagi lebih dekat ke mikrofon.")
    uid = _uid(update)
    from . import ask
    norm = spoken.normalize(heard)
    if not ctx.user_data.get("quick_type") and ask.is_question(norm, has_amount=parse_amount(norm)[0] is not None):
        return await status.edit_text(f"🎙️ <i>“{esc(heard[:300])}”</i>\n\n" + ask.answer(db, uid, update.effective_user.id, norm),
                                      parse_mode=HTML)
    lines = [spoken_accounts(uid, ln) for ln in spoken.segments(heard)]
    forced = ctx.user_data.pop("quick_type", None)
    parsed = parse_input(uid, "\n".join(lines), forced)
    store = ctx.user_data.setdefault("voice", {})
    for old in sorted(store, key=lambda k: store[k].get("t", 0))[:-9]:
        store.pop(old, None)
    key = secrets.token_hex(4)
    store[key] = {"lines": lines, "forced": forced, "heard": heard, "t": time.time()}
    rows = []
    if parsed:
        rows.append([B("✅ Simpan" + (f" ({len(parsed)})" if len(parsed) > 1 else ""), callback_data=f"vc:ok:{key}")])
    rows.append([B("✏️ Ketik ulang", callback_data=f"vc:ed:{key}"), B("❌ Batal", callback_data=f"vc:no:{key}")])
    log.info("Pesan suara %.0f dtk -> %d transaksi (%.1f dtk)", res.get("duration", 0), len(parsed), res.get("seconds", 0))
    await status.edit_text(voice_card(heard, parsed), parse_mode=HTML, reply_markup=K(rows))


@guard
async def on_voice_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    _, action, key = (q.data.split(":") + ["", ""])[:3]
    item = ctx.user_data.get("voice", {}).pop(key, None)
    if not item:
        await q.answer("Sudah diproses atau kedaluwarsa. Kirim ulang pesan suaranya.", show_alert=True)
        return await q.edit_message_reply_markup(None)
    await q.answer()
    heard = f"🎙️ <i>“{esc(item['heard'][:600])}”</i>"
    if action == "no":
        return await q.edit_message_text(heard + "\n\n❌ Dibatalkan, tidak ada yang dicatat.", parse_mode=HTML)
    if action == "ed":
        if item.get("forced"):
            ctx.user_data["quick_type"] = item["forced"]
        txt = "\n".join(item["lines"]) or item["heard"]
        await q.edit_message_text(heard + "\n\n✏️ Salin teks di bawah, perbaiki, lalu kirim sebagai pesan biasa:",
                                  parse_mode=HTML)
        return await reply(update, f"<code>{esc(txt)}</code>")
    uid = _uid(update)
    parsed = parse_input(uid, "\n".join(item["lines"]), item.get("forced"))
    if not parsed:
        return await q.edit_message_text(heard + "\n\n🤔 Nominal tidak ditemukan.", parse_mode=HTML)
    await q.edit_message_text(heard + "\n\n✅ Disimpan.", parse_mode=HTML)
    await save_parsed(update, uid, parsed)


async def handle_await(update: Update, ctx, awaiting: tuple, text: str):
    uid = _uid(update)
    kind, target, ident, field = awaiting  # kind: 'tx'|'pending'
    if field == "amount":
        val, _ = parse_amount(text)
        if val is None:
            v2 = re.sub(r"[^\d]", "", text)
            val = float(v2) if v2 else None
        if not val:
            ctx.user_data["await"] = awaiting
            return await reply(update, "Nominal tidak terbaca, coba lagi (cth: 125000 atau 125rb).")
    elif field == "date":
        val, _ = parse_date_text(text)
        if not val:
            ctx.user_data["await"] = awaiting
            return await reply(update, "Format tanggal: 25/12/2026, 25 des, atau 'kemarin'.")
    else:
        val = text[:120]

    if kind == "tx":
        db.update_tx(ident, **{field: val})
        if field == "note":
            from . import merchants
            merchants.learn_from_tx(db, uid, ident, val)
        await after_save(update, uid, ident)
    else:
        pend = ctx.user_data.get("pending", {}).get(ident)
        if not pend:
            return await reply(update, "Data struk sudah kedaluwarsa, kirim ulang fotonya ya.")
        pend[field] = val
        if field == "note":
            pend["note_edited"] = True
        await show_pending(update, ctx, ident, new=True)


# ====================================================================== OCR flow
def choose_account(uid: int, r, caption: str) -> tuple[int | None, dict | None, str]:
    """Tentukan dompet untuk bukti yang dibaca OCR.

    Return (account_id, dompet_baru, alasan). dompet_baru = {"name","kind"} bila dompet perlu dibuat saat disimpan.
    Urutan: @caption > pilihan yang pernah diingat untuk bank itu > dompet bernama sama > dompet baru (bila
    jelas non-tunai) > tunai (struk bayar tunai) > dompet non-tunai (transfer/QRIS/invoice) > default."""
    from .receipt_parser import EWALLETS

    m = re.search(r"@([\w.-]+)", caption or "")
    if m:
        acc = db.account_by_name(uid, m.group(1))
        if acc:
            return acc["id"], None, "dari caption"
    noncash = r.doc_type in ("transfer", "invoice") or r.pay_method == "noncash"
    if r.bank:
        acc = db.bank_account(uid, r.bank) or db.account_by_name(uid, r.bank)
        if acc:
            return acc["id"], None, f"terdeteksi {r.bank}"
        if noncash:
            kind = "ewallet" if r.bank in EWALLETS else "bank"
            return None, {"name": r.bank, "kind": kind}, f"terdeteksi {r.bank}, dompet baru"
    accs = db.accounts(uid)
    if r.doc_type == "receipt" and r.pay_method == "cash":
        cash = next((a for a in accs if a["kind"] == "cash"), None)
        if cash:
            return cash["id"], None, "dibayar tunai"
    default = db.default_account(uid)
    if noncash:
        if default and default["kind"] != "cash":
            return default["id"], None, "dompet non-tunai default"
        other = next((a for a in accs if a["kind"] in ("bank", "ewallet")), None)
        if other:
            return other["id"], None, "dompet non-tunai"
        return None, {"name": "Rekening Bank", "kind": "bank"}, "bank tidak terbaca, dompet baru"
    return (default["id"] if default else None), None, "dompet default"


@guard
async def on_photo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if msg.photo:
        fobj, fname, mime, size = msg.photo[-1], "photo.jpg", "image/jpeg", msg.photo[-1].file_size
    else:
        doc = msg.document
        fobj, fname, mime, size = doc, doc.file_name or "file", doc.mime_type or "", doc.file_size
    if size and size > 20 * 1024 * 1024:
        return await reply(update, "File terlalu besar (maks 20MB).")

    # file mutasi CSV/XLSX
    if fname.lower().endswith((".csv", ".xlsx", ".xlsm", ".txt")) and "pdf" not in mime:
        data = bytes(await (await fobj.get_file()).download_as_bytearray())
        return await handle_statement(update, ctx, data, fname)

    if not (mime.startswith("image/") or fname.lower().endswith((".pdf", ".jpg", ".jpeg", ".png", ".webp"))
            or mime == "application/pdf"):
        return await reply(update, "Format belum didukung. Kirim foto/JPG/PNG/PDF struk, atau CSV/XLSX mutasi.")

    # beberapa foto sekaligus (album): kumpulkan dulu, baca berurutan, satu ringkasan
    if msg.media_group_id:
        return await _album_add(update, ctx, fobj.file_id, fname, mime)

    status = await reply(update, "🔍 Membaca dokumen…")
    await msg.chat.send_action("typing")
    data = bytes(await (await fobj.get_file()).download_as_bytearray())
    res = await read_document(ctx, _uid(update), update.effective_user.id, data, fname, mime, (msg.caption or "").strip())
    if res["kind"] == "error":
        return await status.edit_text(res["msg"], parse_mode=HTML)
    await status.delete()
    if res["kind"] == "transfer":
        text, kb = inbox_card(res["item"])
        return await reply(update, text, kb)
    await show_pending(update, ctx, res["key"], new=True)


def inbox_card(item) -> tuple[str, K]:
    from . import inbox
    text, kb = inbox.card(db, item)
    return text, K([[B(b["text"], callback_data=b["callback_data"]) for b in row] for row in kb])


async def read_document(ctx, uid: int, actor: int, data: bytes, fname: str, mime: str, caption: str = "") -> dict:
    """Baca satu foto/PDF bukti. Return {"kind": "pending", "key"} | {"kind": "transfer", "item"} |
    {"kind": "error", "msg"}. Tidak ada yang disimpan sebagai transaksi sebelum dikonfirmasi."""
    from .ocr import UNAVAILABLE_MSG, OcrUnavailable
    try:
        ocr = await asyncio.to_thread(extract_text, data, fname, mime)
    except OcrUnavailable as e:
        log.warning("PaddleOCR tidak tersedia: %s", e)
        return {"kind": "error", "msg": "⏳ " + UNAVAILABLE_MSG}
    except Exception as e:  # noqa: BLE001
        log.exception("OCR gagal")
        return {"kind": "error", "msg": f"❌ Gagal membaca dokumen: {esc(str(e))[:200]}"}
    r = parse_ocr(ocr)
    if not r.amount:
        return {"kind": "error", "msg": "😕 Nominal tidak ditemukan pada gambar. Tips: foto lebih dekat, terang, dan "
                                        "tidak miring.\nAtau ketik manual, cth: <code>belanja 85rb</code>"}

    # simpan file bukti
    folder = config.RECEIPT_DIR / str(uid)
    folder.mkdir(parents=True, exist_ok=True)
    ext = ".pdf" if fname.lower().endswith(".pdf") or mime == "application/pdf" else ".jpg"
    path = folder / f"{today():%Y%m%d}_{ocr.image_hash}{ext}"
    path.write_bytes(data)

    # top-up e-wallet / transfer ke rekening sendiri -> kartu pindah dana (bukan pengeluaran)
    if not caption.strip():
        from . import inbox
        tdraft = inbox.draft_from_receipt(db, uid, r, ocr.text)
        if tdraft:
            tdraft.update(source="ocr", receipt_path=str(path), image_hash=ocr.image_hash)
            item = inbox.add_item(db, actor, uid, f"photo:{ocr.image_hash}", tdraft)
            return {"kind": "transfer", "item": item}

    type_ = r.direction
    search_text = " ".join([r.merchant, r.memo, caption, " ".join(n for n, _ in r.items[:8])])
    if r.doc_type == "transfer" and type_ == "income":
        cat, conf, _ = categorize(db, uid, search_text + " transfer masuk", "income")
    else:
        cat, conf, _ = categorize(db, uid, search_text, type_)

    # tentukan dompet otomatis dari bank/e-wallet & cara bayar di dokumen
    acc_id, new_acc, acc_reason = choose_account(uid, r, caption)
    from . import merchants
    sig = merchants.apply(db, uid, r, ocr.text)

    note = r.title
    if r.memo:
        note += f" — {r.memo}"
    if caption:
        note = re.sub(r"@[\w.-]+", "", caption).strip() or note

    key = secrets.token_hex(4)
    pend = {
        "type": type_, "amount": r.amount, "date": r.date or today(), "note": note[:120],
        "merchant": r.merchant, "category_id": cat["id"], "account_id": acc_id, "new_account": new_acc,
        "acc_reason": acc_reason, "bank": r.bank,
        "image_hash": ocr.image_hash, "ref_no": r.ref_no, "raw_text": ocr.text[:4000],
        "receipt_path": str(path), "fee": r.fee, "items": r.items, "doc_type": r.doc_type,
        "confidence": r.confidence, "ocr_conf": ocr.confidence, "notes": r.notes, "cat_conf": conf,
        "amount_line": r.amount_line,
        "alternatives": list(r.alternatives or []),
        "sig": sig,
    }
    warn = far_date_note(pend["date"])
    if warn:
        pend["notes"] = list(pend["notes"]) + [warn]
        pend["confidence"] = min(pend.get("confidence") or 0, 0.5)
    dup = db.find_duplicate(uid, r.amount, pend["date"], ocr.image_hash, r.ref_no or None)
    if dup:
        pend["dup"] = dup["id"]
    pending = ctx.user_data.setdefault("pending", {})
    pending[key] = pend
    if len(pending) > 40:   # batasi memori
        for k in list(pending)[:-40]:
            pending.pop(k, None)
    return {"kind": "pending", "key": key}


def _item_cat(uid: int, name: str, fallback: int | None) -> int | None:
    cat, conf, _ = categorize(db, uid, name, "expense")
    return cat["id"] if conf >= 0.5 else fallback


def _learn_pending_name(uid: int, pend: dict) -> None:
    if pend.get("note_edited") and pend.get("sig") and pend.get("doc_type") != "transfer":
        from . import merchants
        merchants.learn(db, uid, pend["sig"], pend["note"])
        pend["merchant"] = pend["note"][:60]


def _ensure_pending_account(uid: int, pend: dict) -> str:
    """Buat dompet baru yang terdeteksi di dokumen (bila perlu). Return teks pemberitahuan."""
    if not (pend.get("new_account") and not pend.get("account_id")):
        return ""
    na = pend["new_account"]
    existing = db.account_by_name(uid, na["name"])
    pend["account_id"] = existing["id"] if existing else db.add_account(uid, na["name"], na["kind"], 0)
    if existing:
        return ""
    return (f"\n\n🆕 Dompet <b>{esc(na['name'])}</b> dibuat otomatis (saldo awal Rp0). "
            f"Samakan saldonya dengan aplikasi bank: <code>/dompet koreksi {esc(na['name'].replace(' ', '_'))} "
            f"SALDO</code>")


def commit_split(uid: int, pend: dict, pl: dict) -> tuple[list[int], str]:
    """Simpan struk sebagai beberapa transaksi per kategori (S2). Jumlahnya = total struk."""
    created = _ensure_pending_account(uid, pend)
    _learn_pending_name(uid, pend)
    ids = []
    for i, g in enumerate(pl["groups"]):
        first = i == 0
        tx_id = db.add_tx(uid, "expense", g["amount"], category_id=g["category_id"], account_id=pend["account_id"],
                          date_=pend["date"], note=f"{pend['note']} · {g['name']}"[:120], merchant=pend["merchant"],
                          source="ocr", receipt_path=pend["receipt_path"],
                          image_hash=pend["image_hash"] if first else None,
                          ref_no=(pend["ref_no"] or None) if first else None,
                          raw_text=pend["raw_text"] if first else None)
        db.add_items(tx_id, uid, [(n, v, g["category_id"]) for n, v in g["items"]])
        ids.append(tx_id)
    extra = ""
    if pend.get("fee"):
        fee_cat = db.category_by_name(uid, "Biaya Admin", "expense")
        db.add_tx(uid, "expense", pend["fee"], category_id=fee_cat["id"] if fee_cat else None,
                  account_id=pend["account_id"], date_=pend["date"], note=f"Biaya admin {pend['note'][:40]}",
                  source="ocr")
        extra = f"\n➕ Biaya admin {rupiah(pend['fee'])} ikut dicatat."
    return ids, extra + created


def split_text(uid: int, pend: dict, pl: dict) -> str:
    lines = [f"✂️ <b>Pecah struk {rupiah(pend['amount'])} per kategori</b>", ""]
    for g in pl["groups"]:
        n = len(g["items"])
        rest = f" <i>(+{rupiah(g['rest'])} barang tak terbaca)</i>" if g.get("rest") else ""
        lines.append(f"{g['icon']} <b>{esc(g['name'])}</b> — {rupiah(g['amount'])} · {n} barang{rest}")
        names = ", ".join(esc(x[0]) for x in g["items"][:6])
        if names:
            lines.append(f"   <i>{names}{' …' if n > 6 else ''}</i>")
    if pl.get("note"):
        lines += ["", f"ℹ️ {esc(pl['note'])}"]
    lines += ["", f"Jumlah semua bagian = {rupiah(sum(g['amount'] for g in pl['groups']))} (sama dengan total struk)."]
    return "\n".join(lines)


def commit_pending(uid: int, pend: dict) -> tuple[int, str]:
    """Simpan hasil baca foto (setelah dikonfirmasi). Return (id transaksi, teks tambahan)."""
    created = _ensure_pending_account(uid, pend)
    _learn_pending_name(uid, pend)
    tx_id = db.add_tx(uid, pend["type"], pend["amount"], category_id=pend["category_id"],
                      account_id=pend["account_id"], date_=pend["date"], note=pend["note"],
                      merchant=pend["merchant"], source="ocr", receipt_path=pend["receipt_path"],
                      image_hash=pend["image_hash"], ref_no=pend["ref_no"] or None,
                      raw_text=pend["raw_text"])
    if pend.get("cat_learn") or pend.get("cat_conf", 0) < 0.6:
        learn_from(db, uid, pend["note"], pend["merchant"], pend["category_id"])
    if pend.get("items") and pend.get("doc_type") != "transfer":
        db.add_items(tx_id, uid, [(n, v, _item_cat(uid, n, pend["category_id"])) for n, v in pend["items"]])
    extra = ""
    if pend.get("fee") and pend["type"] == "expense":
        fee_cat = db.category_by_name(uid, "Biaya Admin", "expense")
        db.add_tx(uid, "expense", pend["fee"], category_id=fee_cat["id"] if fee_cat else None,
                  account_id=pend["account_id"], date_=pend["date"], note=f"Biaya admin {pend['note'][:40]}",
                  source="ocr")
        extra = f"\n➕ Biaya admin {rupiah(pend['fee'])} ikut dicatat."
    return tx_id, extra + created


# ---------------------------------------------------------------------- album (beberapa foto sekaligus)
ALBUM_WAIT = 2.5   # detik menunggu foto berikutnya dalam satu album


async def _album_add(update: Update, ctx, file_id: str, fname: str, mime: str):
    gid = update.effective_message.media_group_id
    albums = ctx.bot_data.setdefault("albums_in", {})
    al = albums.setdefault(gid, {"files": [], "caption": "", "chat": update.effective_chat.id,
                                 "user": update.effective_user.id, "uid": _uid(update)})
    al["files"].append((update.effective_message.message_id, file_id, fname, mime))
    if update.effective_message.caption:
        al["caption"] = update.effective_message.caption.strip()
    for job in ctx.job_queue.get_jobs_by_name(f"album:{gid}"):
        job.schedule_removal()
    ctx.job_queue.run_once(_album_process, ALBUM_WAIT, data=gid, name=f"album:{gid}",
                           chat_id=al["chat"], user_id=al["user"])


async def _album_process(ctx):
    gid = ctx.job.data
    al = ctx.bot_data.get("albums_in", {}).pop(gid, None)
    if not al:
        return
    ACTOR.set(al["user"])
    files = sorted(al["files"])[:10]
    n = len(files)
    status = await ctx.bot.send_message(al["chat"], f"📚 Membaca {n} dokumen… (0/{n})")
    results = []
    for i, (_, file_id, fname, mime) in enumerate(files, start=1):
        try:
            data = bytes(await (await ctx.bot.get_file(file_id)).download_as_bytearray())
            res = await read_document(ctx, al["uid"], al["user"], data, fname, mime, al["caption"])
        except Exception as e:  # noqa: BLE001
            log.exception("album: gagal membaca")
            res = {"kind": "error", "msg": f"❌ {esc(str(e))[:120]}"}
        results.append(res)
        if i < n:
            try:
                await status.edit_text(f"📚 Membaca {n} dokumen… ({i}/{n})")
            except Exception:  # noqa: BLE001
                pass
    aid = secrets.token_hex(4)
    ctx.user_data.setdefault("albums", {})[aid] = results
    text, kb = album_summary(al["uid"], ctx, results, aid)
    await status.edit_text(text, parse_mode=HTML, reply_markup=kb)


def album_summary(uid: int, ctx, results: list, aid: str, done: dict | None = None) -> tuple[str, K | None]:
    from . import inbox
    pending = ctx.user_data.get("pending", {})
    lines, ok_n, tot_exp, tot_inc = [], 0, 0.0, 0.0
    for i, res in enumerate(results, start=1):
        if done and i in done:
            lines.append(f"{i}. {done[i]}")
            continue
        if res["kind"] == "error":
            lines.append(f"{i}. ❌ <i>tidak terbaca</i> — kirim ulang foto ini sendiri atau ketik manual")
            continue
        if res["kind"] == "transfer":
            it = inbox.get_item(db, res["item"]["id"])
            d = it["draft"]
            src = inbox._acc_label(db, uid, d, "from")
            dst = inbox._acc_label(db, uid, d, "to")
            flag = " ⚠️ <i>mungkin sudah tercatat</i>" if d.get("dup_of") else ""
            need = "" if "❓" not in src + dst else " — <i>pilih dompet lewat Periksa</i>"
            lines.append(f"{i}. 🔁 {src} → {dst} <b>{rupiah(d['amount'])}</b> (pindah dana){flag}{need}")
            if not flag and not need:
                ok_n += 1
            continue
        p = pending.get(res["key"])
        if not p:
            lines.append(f"{i}. ⌛ <i>kedaluwarsa</i>")
            continue
        cat = db.category(p["category_id"]) if p.get("category_id") else None
        acc = (p["new_account"]["name"] + " 🆕") if p.get("new_account") else (
            (db.q1("SELECT name FROM accounts WHERE id=?", (p["account_id"],)) or {"name": "-"})["name"]
            if p.get("account_id") else "-")
        sign = "−" if p["type"] == "expense" else "+"
        flag = f" ⚠️ <i>mungkin duplikat #{p['dup']}</i>" if p.get("dup") else ""
        if not flag and p.get("alternatives"):
            flag = " ⚠️ <i>total belum pasti, pilih lewat Periksa</i>"
        lines.append(f"{i}. {'🧾' if p['doc_type'] != 'transfer' else '🏦'} {esc(p['note'][:40])} "
                     f"<b>{sign}{rupiah(p['amount'])}</b> · {esc(cat['name']) if cat else '-'} · {esc(acc)} · "
                     f"{p['date']:%d/%m}{flag}")
        if not flag:
            ok_n += 1
            if p["type"] == "expense":
                tot_exp += p["amount"]
            else:
                tot_inc += p["amount"]
    head = f"📚 <b>{len(results)} dokumen terbaca</b>" if not done else "📚 <b>Hasil album</b>"
    foot = []
    if tot_exp:
        foot.append(f"Total pengeluaran {rupiah(tot_exp)}")
    if tot_inc:
        foot.append(f"pemasukan {rupiah(tot_inc)}")
    text = head + "\n\n" + "\n".join(lines) + ("\n\n" + " · ".join(foot) if foot and not done else "")
    if done:
        return text, None
    rows = []
    if ok_n:
        rows.append([B(f"✅ Simpan semua ({ok_n})", callback_data=f"al:ok:{aid}"),
                     B("❌ Batal semua", callback_data=f"al:no:{aid}")])
    else:
        rows.append([B("❌ Batal semua", callback_data=f"al:no:{aid}")])
    rows.append([B("🔎 Periksa satu per satu", callback_data=f"al:rv:{aid}")])
    if ok_n < sum(1 for r in results if r["kind"] != "error"):
        text += "\n\n<i>Yang bertanda ⚠️ atau perlu pilih dompet tidak ikut \"Simpan semua\" — periksa satu per satu.</i>"
    return text, K(rows)


@guard
async def on_album_cb(update: Update, ctx):
    from . import inbox
    q = update.callback_query
    await q.answer()
    _, act, aid = q.data.split(":")
    uid = _uid(update)
    results = ctx.user_data.get("albums", {}).get(aid)
    if not results:
        return await q.edit_message_text("⌛ Data album kedaluwarsa. Kirim ulang fotonya.")
    pending = ctx.user_data.setdefault("pending", {})
    if act == "no":
        for res in results:
            if res["kind"] == "pending":
                pending.pop(res["key"], None)
            elif res["kind"] == "transfer":
                db.run("UPDATE inbox_items SET status='ignored' WHERE id=? AND status='pending'", (res["item"]["id"],))
        ctx.user_data["albums"].pop(aid, None)
        return await q.edit_message_text("❌ Album dibatalkan. Tidak ada yang dicatat.")
    if act == "rv":
        await q.edit_message_reply_markup(None)
        for res in results:
            if res["kind"] == "pending" and res["key"] in pending:
                await show_pending(update, ctx, res["key"], new=True)
            elif res["kind"] == "transfer":
                it = inbox.get_item(db, res["item"]["id"])
                if it and it["status"] == "pending":
                    text, kb = inbox_card(it)
                    await q.message.reply_text(text, parse_mode=HTML, reply_markup=kb)
        ctx.user_data["albums"].pop(aid, None)
        return
    if act == "ok":
        done, left = {}, []
        for i, res in enumerate(results, start=1):
            if res["kind"] == "pending":
                p = pending.get(res["key"])
                if not p or p.get("dup") or p.get("alternatives"):
                    if p:
                        left.append(res)
                    continue
                tx_id, _ = commit_pending(uid, p)
                pending.pop(res["key"], None)
                t = db.get_tx(tx_id, uid)
                sign = "−" if t["type"] == "expense" else "+"
                done[i] = f"✅ #{tx_id} {esc(t['note'][:40])} {sign}{rupiah(t['amount'])} · {esc(t['cat_name'] or '-')}"
            elif res["kind"] == "transfer":
                it = inbox.get_item(db, res["item"]["id"])
                if not it or it["status"] != "pending" or it["draft"].get("dup_of"):
                    if it and it["status"] == "pending":
                        left.append(res)
                    continue
                try:
                    tx_id = inbox.save(db, it, update.effective_user.id)
                except ValueError:
                    left.append(res)
                    continue
                t = db.get_tx(tx_id, uid)
                done[i] = f"✅ #{tx_id} 🔁 {esc(t['acc_name'] or '?')} → {esc(t['to_acc_name'] or '?')} {rupiah(t['amount'])}"
        text, _ = album_summary(uid, ctx, results, aid, done)
        text += f"\n\n{len(done)} transaksi tersimpan. Ubah lewat /riwayat bila perlu."
        await q.edit_message_text(text, parse_mode=HTML)
        ctx.user_data["albums"].pop(aid, None)
        for res in left:   # yang perlu dicek tampil sebagai kartu masing-masing
            if res["kind"] == "pending":
                await show_pending(update, ctx, res["key"], new=True)
            else:
                text2, kb = inbox_card(inbox.get_item(db, res["item"]["id"]))
                await q.message.reply_text(text2, parse_mode=HTML, reply_markup=kb)


@guard
async def on_menu_cb(update: Update, ctx):
    """Tombol "☰ Menu" (mn:…) dan pilihan jenis di "✍️ Catat" (ct:…)."""
    q = update.callback_query
    await q.answer()
    kind, val = q.data.split(":", 1)
    if kind == "ct":
        ctx.user_data["quick_type"] = val
        hint = {"expense": "makan siang 25rb", "income": "gaji 5jt @bca", "transfer": "500rb bca ke gopay"}[val]
        return await q.message.reply_text(f"Ketik {QUICK_TYPE_LABEL[val]}, cth: <code>{hint}</code>", parse_mode=HTML)
    from . import inbox_bot, webcmds
    fn = {"budget": cmd_budget, "grafik": cmd_grafik, "insight": cmd_insight, "target": cmd_target,
          "hutang": cmd_hutang, "rutin": cmd_rutin, "export": cmd_export, "dompet": cmd_dompet,
          "kategori": cmd_kategori, "bantuan": cmd_help, "laporanpdf": inbox_bot.cmd_laporanpdf,
          "dashboard": webcmds.cmd_dashboard, "backup": inbox_bot.cmd_backup}.get(val)
    if fn:
        ctx.args = []
        await getattr(fn, "__wrapped__", fn)(update, ctx)


async def announce_menu(app):
    """Sekali setelah update: kirim keyboard menu baru ke semua pengguna (tanpa harus /start)."""
    from . import inbox
    if inbox.get_setting(db, "menu_kb_version", 0) >= MENU_KB_VERSION:
        return
    inbox.set_setting(db, "menu_kb_version", MENU_KB_VERSION)
    for u in db.all_users():
        if not u["chat_id"] or (config.ALLOWED_USER_IDS and u["id"] not in config.ALLOWED_USER_IDS):
            continue
        try:
            await app.bot.send_message(u["chat_id"], "✨ <b>Menu baru</b> di bawah kolom chat:\n"
                                       "✍️ Catat · 📷 Scan · 👛 Saldo · 📊 Laporan · 📜 Riwayat · ☰ Menu\n\n"
                                       "📷 Sekarang juga bisa kirim <b>beberapa foto struk sekaligus</b> (album).",
                                       parse_mode=HTML, reply_markup=MAIN_KB)
        except Exception as e:  # noqa: BLE001
            log.warning("kirim menu baru gagal: %s", e)


def pending_text(uid: int, p: dict) -> str:
    cat = db.category(p["category_id"]) if p.get("category_id") else None
    acc = db.q1("SELECT name FROM accounts WHERE id=?", (p["account_id"],)) if p.get("account_id") else None
    if p.get("new_account"):
        acc_txt = f"{esc(p['new_account']['name'])} 🆕 <i>(dompet baru, dibuat saat disimpan)</i>"
    else:
        acc_txt = esc(acc["name"]) if acc else "-"
        if p.get("acc_reason"):
            acc_txt += f" <i>({esc(p['acc_reason'])})</i>"
    doc = {"receipt": "🧾 Struk", "invoice": "📄 Invoice", "transfer": "🏦 Bukti transfer"}[p["doc_type"]]
    jenis = "💸 Pengeluaran" if p["type"] == "expense" else "💰 Pemasukan"
    conf = p["confidence"]
    meter = "🟢 tinggi" if conf >= 0.8 else "🟡 sedang" if conf >= 0.55 else "🔴 rendah — mohon cek"
    d = p["date"]
    lines = [f"{doc} terbaca  ·  keyakinan {meter}", "",
             f"Jenis   : {jenis}",
             f"Nominal : <b>{rupiah(p['amount'])}</b>",
             f"Tanggal : {d:%d/%m/%Y}",
             f"Catatan : {esc(p['note'])}",
             f"Kategori: {cat['icon'] + ' ' + esc(cat['name']) if cat else '-'}",
             f"Dompet  : {acc_txt}"]
    if p.get("ref_no"):
        lines.append(f"No. ref : <code>{esc(p['ref_no'])}</code>")
    if p.get("fee"):
        lines.append(f"Biaya admin terdeteksi: {rupiah(p['fee'])} (akan dicatat terpisah)")
    if p.get("items"):
        lines += ["", f"<b>Barang terdeteksi ({len(p['items'])})</b> — disimpan sebagai rincian:"]
        for n, v in p["items"][:12]:
            lines.append(f"• {esc(n)} — {rupiah(v)}")
        if len(p["items"]) > 12:
            lines.append(f"… +{len(p['items']) - 12} item")
    for n in p.get("notes", []):
        lines.append(f"<i>ℹ️ {esc(n)}</i>")
    if p.get("amount_line"):
        lines.append(f"<i>Sumber nominal: “{esc(p['amount_line'][:50])}”</i>")
    if p.get("dup"):
        lines += ["", f"⚠️ <b>Kemungkinan duplikat</b> dengan transaksi #{p['dup']}. Tetap simpan?"]
    return "\n".join(lines)


def pending_kb(key: str, p: dict | None = None) -> K:
    rows = []
    if p and p.get("alternatives"):
        choices = [p["amount"]] + [a for a in p["alternatives"] if a != p["amount"]]
        rows.append([B(("✓ " if i == 0 else "") + rupiah(a), callback_data=f"pv:{key}:{i}")
                     for i, a in enumerate(choices[:3])])
    if p and p.get("type") == "expense" and p.get("doc_type") != "transfer" and len(p.get("items") or []) >= 2:
        rows.append([B("✂️ Pecah per kategori", callback_data=f"px:{key}")])
    return K(rows + [
        [B("✅ Simpan", callback_data=f"ps:{key}"), B("❌ Batal", callback_data=f"pc:{key}")],
        [B("💵 Nominal", callback_data=f"pe:{key}:amount"), B("📅 Tanggal", callback_data=f"pd:{key}"),
         B("📝 Catatan", callback_data=f"pe:{key}:note")],
        [B("🏷 Kategori", callback_data=f"pk:{key}"), B("👛 Dompet", callback_data=f"pa:{key}"),
         B("🔄 Masuk/Keluar", callback_data=f"pf:{key}")],
        [B("📃 Lihat teks OCR", callback_data=f"po:{key}")],
    ])


async def show_pending(update: Update, ctx, key: str, new=False):
    uid = _uid(update)
    p = ctx.user_data.get("pending", {}).get(key)
    if not p:
        return
    text = pending_text(uid, p)
    if new or not update.callback_query:
        await reply(update, text, pending_kb(key, p))
    else:
        await update.callback_query.edit_message_text(text, parse_mode=HTML, reply_markup=pending_kb(key, p))


async def handle_statement(update: Update, ctx, data: bytes, fname: str):
    uid = _uid(update)
    try:
        rows = await asyncio.to_thread(parse_statement, db, uid, data, fname)
    except Exception as e:  # noqa: BLE001
        return await reply(update, f"❌ Gagal membaca file mutasi: {esc(str(e))[:300]}")
    if not rows:
        return await reply(update, "Tidak ada baris transaksi yang terbaca.")
    key = secrets.token_hex(4)
    ctx.user_data.setdefault("imports", {})[key] = {"rows": rows, "account_id": None}
    acc_guess = None
    for a in db.accounts(uid):
        if a["name"].lower() in fname.lower():
            acc_guess = a
    ctx.user_data["imports"][key]["account_id"] = (acc_guess or db.default_account(uid))["id"]
    await reply(update, import_text(uid, ctx.user_data["imports"][key]), import_kb(key))


def import_text(uid, imp) -> str:
    rows = imp["rows"]
    acc = db.q1("SELECT name FROM accounts WHERE id=?", (imp["account_id"],))
    exp = sum(r["amount"] for r in rows if r["type"] == "expense")
    inc = sum(r["amount"] for r in rows if r["type"] == "income")
    ds = sorted(r["date"] for r in rows)
    lines = [f"📥 <b>Import mutasi</b>: {len(rows)} transaksi",
             f"Periode {ds[0]:%d/%m/%Y} – {ds[-1]:%d/%m/%Y}",
             f"Keluar {rupiah(exp)} · Masuk {rupiah(inc)}",
             f"Ke dompet: <b>{esc(acc['name']) if acc else '-'}</b>", "", "<b>Contoh 8 baris pertama:</b>"]
    for r in rows[:8]:
        sign = "+" if r["type"] == "income" else "−"
        lines.append(f"{r['date']:%d/%m} {sign}{rupiah(r['amount'])} · {esc(r['note'][:28])} → {esc(r['category_name'])}")
    lines.append("\nTransaksi yang sama persis (tanggal+nominal+keterangan) akan dilewati.")
    return "\n".join(lines)


def import_kb(key):
    return K([[B("✅ Import semua", callback_data=f"is:{key}"), B("👛 Ganti dompet", callback_data=f"ia:{key}")],
              [B("❌ Batal", callback_data=f"ic:{key}")]])


# ====================================================================== callbacks
@guard
async def on_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = _uid(update)
    data = q.data or ""
    parts = data.split(":")
    act = parts[0]
    await q.answer()

    async def edit(text, kb=None):
        try:
            await q.edit_message_text(text, parse_mode=HTML, reply_markup=kb, disable_web_page_preview=True)
        except Exception as e:  # pesan tidak berubah dll.
            log.debug("edit gagal: %s", e)

    if act == "noop":
        return await q.edit_message_reply_markup(None)

    # ---------- laporan periode
    if act == "rp":
        s, e, label = period_range(parts[1])
        return await edit(reports.summary_text(db, uid, s, e, label), _period_kb("rp"))

    # ---------- riwayat
    if act == "hp":
        return await send_history(update, uid, int(parts[1]), search=parts[2] or None, edit=True)
    if act == "tv":
        t = db.get_tx(int(parts[1]), uid)
        if not t:
            return await q.message.reply_text("Transaksi tidak ditemukan.")
        return await q.message.reply_text(tx_card(t), parse_mode=HTML, reply_markup=tx_kb(t["id"], t["type"]))

    # ---------- transaksi tersimpan
    if act in ("tc", "ta", "tf", "td", "te", "tx", "tX", "tcs", "tas", "tds", "ti"):
        tx_id = int(parts[1])
        t = db.get_tx(tx_id, uid)
        if not t:
            return await edit("Transaksi sudah tidak ada.")
        if act == "ti":   # S3: rincian barang
            return await q.message.reply_text(items_text(t), parse_mode=HTML)
        if act == "tc":
            return await edit(tx_card(t) + "\n\nPilih kategori:", cat_kb(uid, t["type"], f"tcs:{tx_id}"))
        if act == "tcs":
            cat_id = int(parts[2])
            db.update_tx(tx_id, category_id=cat_id)
            learn_from(db, uid, t["note"], t["merchant"], cat_id)
            t = db.get_tx(tx_id, uid)
            return await edit(tx_card(t) + "\n\n🧠 Tersimpan & diingat untuk transaksi serupa.", tx_kb(tx_id, t["type"]))
        if act == "ta":
            return await edit(tx_card(t) + "\n\nPilih dompet:", acc_kb(uid, f"tas:{tx_id}"))
        if act == "tas":
            db.update_tx(tx_id, account_id=int(parts[2]))
            t = db.get_tx(tx_id, uid)
            return await edit(tx_card(t), tx_kb(tx_id, t["type"]))
        if act == "tf":
            new_type = "income" if t["type"] == "expense" else "expense"
            cat, _, _ = categorize(db, uid, t["note"] + " " + (t["merchant"] or ""), new_type)
            db.update_tx(tx_id, type=new_type, category_id=cat["id"])
            t = db.get_tx(tx_id, uid)
            return await edit(tx_card(t), tx_kb(tx_id, t["type"]))
        if act == "td":
            return await edit(tx_card(t) + "\n\nPilih tanggal:", date_kb(f"tds:{tx_id}"))
        if act == "tds":
            if parts[2] == "ketik":
                ctx.user_data["await"] = ("tx", None, tx_id, "date")
                return await q.message.reply_text("Ketik tanggal (cth: 25/12/2026 atau 25 des):")
            db.update_tx(tx_id, date=parts[2])
            t = db.get_tx(tx_id, uid)
            return await edit(tx_card(t), tx_kb(tx_id, t["type"]))
        if act == "te":
            field = parts[2]
            ctx.user_data["await"] = ("tx", None, tx_id, field)
            label = "nominal baru (cth: 125rb)" if field == "amount" else "catatan baru"
            return await q.message.reply_text(f"Ketik {label}:")
        if act == "tx":
            return await edit(tx_card(t) + "\n\nYakin hapus?",
                              K([[B("🗑 Ya, hapus", callback_data=f"tX:{tx_id}"),
                                  B("Batal", callback_data=f"tv0:{tx_id}")]]))
        if act == "tX":
            db.delete_tx(tx_id, uid)
            return await edit(f"🗑 Transaksi #{tx_id} dihapus.")
    if act == "tv0":
        t = db.get_tx(int(parts[1]), uid)
        return await edit(tx_card(t), tx_kb(t["id"], t["type"])) if t else None

    # ---------- pending OCR
    if act in ("ps", "pc", "pe", "pd", "pds", "pk", "pks", "pa", "pas", "pf", "po", "pv", "px", "pxs", "pxb"):
        key = parts[1]
        pend = ctx.user_data.get("pending", {}).get(key)
        if not pend:
            return await edit("⌛ Data sudah kedaluwarsa / sudah diproses. Kirim ulang dokumennya.")
        if act == "pc":
            ctx.user_data["pending"].pop(key, None)
            return await edit("❌ Dibatalkan.")
        if act == "pv":   # S1: pilih angka total yang benar
            choices = [pend["amount"]] + [a for a in pend.get("alternatives", []) if a != pend["amount"]]
            i = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
            if 0 <= i < len(choices):
                pend["amount"] = choices[i]
            pend["alternatives"] = []
            pend["notes"] = [n for n in pend.get("notes", []) if not n.startswith("⚠️ Angka total")] + \
                [f"Total dipilih: {rupiah(pend['amount'])} ✔"]
            pend["confidence"] = max(pend.get("confidence", 0), 0.8)
            return await show_pending(update, ctx, key)
        if act in ("px", "pxs"):   # S2: pecah per kategori
            from . import split
            pl = split.plan(db, uid, pend.get("items") or [], pend["amount"], pend.get("category_id"))
            if not pl or len(pl["groups"]) < 2:
                await q.answer("Semua barang masuk satu kategori, tidak perlu dipecah.", show_alert=True)
                return await show_pending(update, ctx, key)
            if act == "px":
                return await edit(split_text(uid, pend, pl), K([
                    [B(f"✅ Simpan {len(pl['groups'])} transaksi", callback_data=f"pxs:{key}")],
                    [B("↩️ Kembali (simpan utuh)", callback_data=f"pxb:{key}")]]))
            ctx.user_data["pending"].pop(key, None)
            ids, extra = commit_split(uid, pend, pl)
            lines = [f"✅ <b>Struk dicatat sebagai {len(ids)} transaksi</b>", ""]
            for tx_id in ids:
                t = db.get_tx(tx_id, uid)
                lines.append(f"<code>#{tx_id}</code> {t['cat_icon'] or ''} {esc(t['cat_name'] or '-')} — "
                             f"<b>{rupiah(t['amount'])}</b>")
            t0 = db.get_tx(ids[0], uid)
            lines.append(f"\nTanggal {date.fromisoformat(t0['date']):%d/%m/%Y} · dompet {esc(t0['acc_name'] or '-')}")
            lines.append(other_month_note(date.fromisoformat(t0["date"])).strip())
            if t0["account_id"]:
                lines.append(f"👛 Saldo {esc(t0['acc_name'])}: {rupiah(db.balance(t0['account_id']))}")
            lines.append("Rincian barang tersimpan di tiap transaksi (tombol 🧾 di /riwayat).")
            return await edit("\n".join(lines) + extra,
                              K([[B(f"🧾 #{i}", callback_data=f"ti:{i}") for i in ids[:4]]]))
        if act == "pxb":
            return await show_pending(update, ctx, key)
        if act == "po":
            raw = pend.get("raw_text", "")[:3500]
            return await q.message.reply_text(f"<b>Teks OCR:</b>\n<pre>{esc(raw)}</pre>", parse_mode=HTML)
        if act == "pf":
            pend["type"] = "income" if pend["type"] == "expense" else "expense"
            cat, _, _ = categorize(db, uid, pend["note"] + " " + pend["merchant"], pend["type"])
            pend["category_id"] = cat["id"]
            return await show_pending(update, ctx, key)
        if act == "pk":
            return await edit(pending_text(uid, pend) + "\n\nPilih kategori:", cat_kb(uid, pend["type"], f"pks:{key}"))
        if act == "pks":
            pend["category_id"] = int(parts[2])
            pend["cat_learn"] = True
            return await show_pending(update, ctx, key)
        if act == "pa":
            return await edit(pending_text(uid, pend) + "\n\nPilih dompet:", acc_kb(uid, f"pas:{key}"))
        if act == "pas":
            pend["account_id"] = int(parts[2])
            pend["new_account"] = None
            if pend.get("bank"):
                db.remember_bank_account(uid, pend["bank"], pend["account_id"])
                pend["acc_reason"] = f"diingat untuk bukti {pend['bank']}"
            else:
                pend["acc_reason"] = "dipilih"
            return await show_pending(update, ctx, key)
        if act == "pd":
            return await edit(pending_text(uid, pend) + "\n\nPilih tanggal:", date_kb(f"pds:{key}"))
        if act == "pds":
            if parts[2] == "ketik":
                ctx.user_data["await"] = ("pending", None, key, "date")
                return await q.message.reply_text("Ketik tanggal (cth: 25/12/2026):")
            pend["date"] = date.fromisoformat(parts[2])
            return await show_pending(update, ctx, key)
        if act == "pe":
            ctx.user_data["await"] = ("pending", None, key, parts[2])
            return await q.message.reply_text("Ketik nominal yang benar:" if parts[2] == "amount" else "Ketik catatan:")
        if act == "ps":
            ctx.user_data["pending"].pop(key, None)
            tx_id, extra = commit_pending(uid, pend)
            t = db.get_tx(tx_id, uid)
            text = tx_card(t) + extra
            if t["type"] == "expense":
                alert = reports.budget_alert(db, uid, t["category_id"], date.fromisoformat(t["date"]))
                if alert:
                    text += "\n\n" + alert
            if t["account_id"]:
                text += f"\n\n👛 Saldo {esc(t['acc_name'])}: {rupiah(db.balance(t['account_id']))}"
            text += other_month_note(date.fromisoformat(t["date"]))
            return await edit(text, tx_kb(tx_id, t["type"]))

    # ---------- import mutasi
    if act in ("is", "ia", "ias", "ic"):
        key = parts[1]
        imp = ctx.user_data.get("imports", {}).get(key)
        if not imp:
            return await edit("⌛ Data import kedaluwarsa. Kirim ulang filenya.")
        if act == "ic":
            ctx.user_data["imports"].pop(key, None)
            return await edit("❌ Import dibatalkan.")
        if act == "ia":
            return await edit(import_text(uid, imp) + "\n\nPilih dompet:", acc_kb(uid, f"ias:{key}"))
        if act == "ias":
            imp["account_id"] = int(parts[2])
            return await edit(import_text(uid, imp), import_kb(key))
        if act == "is":
            ctx.user_data["imports"].pop(key, None)
            added = skipped = 0
            for r in imp["rows"]:
                exists = db.q1("SELECT id FROM transactions WHERE user_id=? AND date=? AND amount=? AND note=?",
                               (uid, r["date"].isoformat(), r["amount"], r["note"]))
                if exists:
                    skipped += 1
                    continue
                db.add_tx(uid, r["type"], r["amount"], category_id=r["category_id"], account_id=imp["account_id"],
                          date_=r["date"], note=r["note"], source="import")
                added += 1
            return await edit(f"✅ Import selesai: {added} ditambahkan, {skipped} dilewati (duplikat).\n"
                              "Cek /laporan atau koreksi saldo dengan /dompet koreksi.")


# ====================================================================== jobs
async def job_recurring(ctx: ContextTypes.DEFAULT_TYPE):
    t = today()
    for r in db.due_recurring(t):
        d = date.fromisoformat(r["next_date"])
        while d <= t:
            tx_id = db.add_tx(r["user_id"], r["type"], r["amount"], category_id=r["category_id"],
                              account_id=r["account_id"], date_=d, note=r["note"], source="recurring")
            for u in members(db, r["user_id"]):
                if not u["chat_id"]:
                    continue
                try:
                    await ctx.bot.send_message(u["chat_id"], "🔁 Transaksi rutin dicatat otomatis:\n\n" +
                                               tx_card(db.get_tx(tx_id)), parse_mode=HTML,
                                               reply_markup=tx_kb(tx_id, r["type"]))
                except Exception as e:  # noqa: BLE001
                    log.warning("kirim rutin gagal: %s", e)
            d = next_occurrence(d, r["freq"])
        db.advance_recurring(r["id"], d)


async def job_daily(ctx: ContextTypes.DEFAULT_TYPE):
    t = today()
    for u in db.all_users():
        if not u["reminder_on"] or not u["chat_id"]:
            continue
        uid = book_uid(u["id"])
        tot = db.totals(uid, t, t)
        lines = [f"🌙 <b>Rekap hari ini ({t:%d/%m})</b>"]
        if tot["count"] == 0:
            lines.append("Belum ada transaksi tercatat hari ini. Ada pengeluaran yang terlewat? ✍️")
        else:
            lines.append(f"💸 Keluar {rupiah(tot['expense'])} · 💰 Masuk {rupiah(tot['income'])} · {tot['count']} transaksi")
        budget = next((b for b in db.budgets(uid) if b["category_id"] is None), None)
        if budget:
            s, e = (t.replace(day=1), t)
            spent = db.spent(uid, s, e)
            lines.append(f"🎯 Budget bulan ini: {rupiah(spent)} / {rupiah(budget['amount'])} "
                         f"({spent / budget['amount'] * 100:.0f}%)")
        due = db.debts_due(uid, t + timedelta(days=3))
        for d in due:
            word = "bayar ke" if d["kind"] == "hutang" else "tagih ke"
            lines.append(f"⏰ Jatuh tempo {date.fromisoformat(d['due']):%d/%m}: {word} {esc(d['person'])} "
                         f"{rupiah(d['amount'] - d['paid'])}")
        try:
            await ctx.bot.send_message(u["chat_id"], "\n".join(lines), parse_mode=HTML)
        except Exception as e:  # noqa: BLE001
            log.warning("reminder gagal: %s", e)


async def job_monthly(ctx: ContextTypes.DEFAULT_TYPE):
    t = today()
    if t.day != 1:
        return
    for u in db.all_users():
        if not u["chat_id"]:
            continue
        s, e, label = period_range("bulanlalu", t)
        try:
            await ctx.bot.send_message(u["chat_id"], "📅 <b>Laporan bulan lalu</b>\n\n" +
                                       reports.summary_text(db, book_uid(u["id"]), s, e, label), parse_mode=HTML)
            from . import pdfreport
            pdf = await asyncio.to_thread(pdfreport.build, db, book_uid(u["id"]), s, e)
            await ctx.bot.send_document(u["chat_id"], InputFile(io.BytesIO(pdf), filename=pdfreport.filename(s, e)),
                                        caption="📄 Laporan lengkap bulan lalu (PDF)")
        except Exception as e:  # noqa: BLE001
            log.warning("laporan bulanan gagal: %s", e)

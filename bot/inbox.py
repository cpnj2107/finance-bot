"""Email transaksi dari Gmail -> kartu konfirmasi di Telegram ([✅ Simpan] [❌ Abaikan]).

Alur: skrip Google Apps Script di akun Gmail pengguna (lihat script_text) mengirim email dari bank/aplikasi
ke POST /api/inbox dengan kunci rahasia. Server membaca nominal/tanggal/dompet (receipt_parser), mengenali
PINDAH DANA (top-up e-wallet, antar rekening sendiri, tarik tunai, bayar kartu kredit), lalu mengirim
kartu ke Telegram pemilik kunci. Tidak ada yang tersimpan sebelum pengguna menekan ✅ Simpan.
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import logging
import re
import secrets
import threading
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

from . import config
from .db import DB

log = logging.getLogger("financebot.inbox")

SCHEMA = """
CREATE TABLE IF NOT EXISTS inbox_keys (
    key_hash TEXT PRIMARY KEY,
    tg_id INTEGER NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS inbox_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    msg_id TEXT UNIQUE,
    tg_id INTEGER NOT NULL,
    book INTEGER NOT NULL,
    status TEXT DEFAULT 'pending',      -- pending | saved | ignored
    draft TEXT NOT NULL,
    tx_id INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""

# pengirim email -> dompet SUMBER yang pasti (email notifikasi bank / e-wallet)
SENDER_WALLET = [
    (r"@bca\.co\.id|klikbca", "BCA", "bank"),
    (r"bankmandiri|livin", "Mandiri", "bank"),
    (r"@bri\.co\.id|brimo", "BRI", "bank"),
    (r"@bni\.co\.id|wondr", "BNI", "bank"),
    (r"bankbsi|@bsi\.co\.id", "BSI", "bank"),
    (r"cimbniaga|octo", "CIMB Niaga", "bank"),
    (r"permatabank", "Permata", "bank"),
    (r"danamon", "Danamon", "bank"),
    (r"@btn\.co\.id", "BTN", "bank"),
    (r"jago\.com|bankjago", "Jago", "bank"),
    (r"seabank", "SeaBank", "bank"),
    (r"blubybcadigital|@blu", "blu", "bank"),
    (r"jenius|btpn", "Jenius", "bank"),
    (r"@ovo\.id", "OVO", "ewallet"),
    (r"@dana\.id", "DANA", "ewallet"),
    (r"gopay\.co\.id", "GoPay", "ewallet"),
    (r"linkaja", "LinkAja", "ewallet"),
]
EWALLET_RX = re.compile(r"\b(go-?pay|ovo|dana|shopee\s*pay|link\s*aja|gopay\s*coins)\b", re.I)
EWALLET_NAME = {"gopay": "GoPay", "go-pay": "GoPay", "ovo": "OVO", "dana": "DANA", "shopeepay": "ShopeePay",
                "shopee pay": "ShopeePay", "linkaja": "LinkAja", "link aja": "LinkAja"}
TOPUP_RX = re.compile(r"top\s*-?\s*up|isi\s*saldo|tambah\s*saldo", re.I)
CASHOUT_RX = re.compile(r"tarik\s*tunai|penarikan\s*tunai|cash\s*withdrawal|withdrawal\s*atm|tarik\s*uang", re.I)
CC_RX = re.compile(r"pembayaran\s*kartu\s*kredit|credit\s*card\s*payment|bayar\s*kartu\s*kredit", re.I)
GREETING_RX = re.compile(r"^\s*(?:hello|halo|hai|hi|dear|yth\.?|kepada)\s+([A-Za-z][A-Za-z .'-]{2,60}?)\s*[,!:]?\s*$",
                         re.I | re.M)


# ============================================================ skema & pengaturan
def ensure_schema(db: DB):
    if getattr(db, "_inbox_ready", False):
        return
    with db.lock:
        db.conn.executescript(SCHEMA)
        db.conn.commit()
    db._inbox_ready = True


def get_setting(db: DB, key: str, default=None):
    ensure_schema(db)
    row = db.q1("SELECT value FROM app_settings WHERE key=?", (key,))
    return json.loads(row["value"]) if row else default


def set_setting(db: DB, key: str, value):
    db.run("INSERT INTO app_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
           (key, json.dumps(value)))


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def new_key(db: DB, tg_id: int) -> str:
    """Kunci baru untuk skrip Gmail milik tg_id (kunci lama orang itu otomatis tidak berlaku)."""
    ensure_schema(db)
    key = "fbk_" + secrets.token_urlsafe(24)
    db.run("DELETE FROM inbox_keys WHERE tg_id=?", (tg_id,))
    db.run("INSERT INTO inbox_keys(key_hash,tg_id) VALUES(?,?)", (_h(key), tg_id))
    return key


def key_owner(db: DB, key: str | None) -> int | None:
    if not key or len(key) > 100:
        return None
    ensure_schema(db)
    row = db.q1("SELECT tg_id FROM inbox_keys WHERE key_hash=?", (_h(key),))
    return row["tg_id"] if row else None


# ============================================================ skrip Google Apps Script
SENDERS_QUERY = ("from:(bca.co.id OR bankmandiri.co.id OR bri.co.id OR bni.co.id OR bankbsi.co.id OR cimbniaga.co.id "
                 "OR permatabank.co.id OR danamon.co.id OR jago.com OR seabank.co.id OR jenius.com OR ovo.id OR dana.id "
                 "OR gopay.co.id OR gojek.com OR grab.com OR tokopedia.com OR shopee.co.id OR linkaja.id OR pln.co.id)")


def script_text(url: str, key: str, label: str = "") -> str:
    return f"""// Skrip penghubung Gmail -> {label or config.WEB_APP_NAME} (Asisten Keuangan)
// Hanya email dari bank/aplikasi di bawah yang dikirim. Email lain tidak pernah keluar dari Gmail.
// Cara pasang: jalankan fungsi "pasang" sekali (tombol ▶ Jalankan), lalu izinkan aksesnya.
const ALAMAT = "{url}";
const KUNCI = "{key}";   // rahasia: jangan dibagikan. Ganti kapan saja dengan /gmail di bot.
const PENGIRIM = "{SENDERS_QUERY}";

function pasang() {{
  ScriptApp.getProjectTriggers().forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger("kirimEmailTransaksi").timeBased().everyMinutes(5).create();
  const p = PropertiesService.getScriptProperties();
  if (!p.getProperty("terakhir")) p.setProperty("terakhir", String(Math.floor(Date.now() / 1000) - 3 * 86400));
  kirimEmailTransaksi();
}}

function kirimEmailTransaksi() {{
  const p = PropertiesService.getScriptProperties();
  const sejak = Number(p.getProperty("terakhir") || Math.floor(Date.now() / 1000) - 86400);
  let terbaru = sejak, kirim = [];
  const threads = GmailApp.search(PENGIRIM + " after:" + sejak, 0, 50);
  threads.forEach(t => t.getMessages().forEach(m => {{
    const ts = Math.floor(m.getDate().getTime() / 1000);
    if (ts <= sejak) return;
    terbaru = Math.max(terbaru, ts);
    kirim.push({{
      id: m.getId(), from: m.getFrom(), subject: m.getSubject(), date: m.getDate().toISOString(),
      text: m.getPlainBody().slice(0, 20000),
      attachments: m.getAttachments().filter(a => a.getContentType() === "application/pdf" && a.getSize() < 3e6)
        .slice(0, 2).map(a => ({{ name: a.getName(), mime: a.getContentType(), b64: Utilities.base64Encode(a.getBytes()) }}))
    }});
  }}));
  for (let i = 0; i < kirim.length; i += 10) {{
    const r = UrlFetchApp.fetch(ALAMAT, {{
      method: "post", contentType: "application/json", headers: {{ "X-Inbox-Key": KUNCI }},
      payload: JSON.stringify({{ messages: kirim.slice(i, i + 10) }}), muteHttpExceptions: true
    }});
    if (r.getResponseCode() !== 200) throw new Error("Server menolak (" + r.getResponseCode() + "): " + r.getContentText());
  }}
  p.setProperty("terakhir", String(terbaru));
}}
"""


# ============================================================ membaca email
def _clean_text(s: str) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"<style.*?</style>|<script.*?</script>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>|</p>|</tr>|</div>|</h\d>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"[ \t ]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()


def _sender_wallet(sender: str) -> tuple[str, str] | None:
    for rx, name, kind in SENDER_WALLET:
        if re.search(rx, sender or "", re.I):
            return name, kind
    return None


def _label_of(sender: str) -> str:
    m = re.match(r'\s*"?([^"<]+?)"?\s*<', sender or "")
    return (m.group(1) if m else (sender or "Email")).strip()[:30]


def learn_names(db: DB, text: str) -> list[str]:
    """Nama pemilik rekening dari sapaan email bank ("Hello NAMA,") -> dipakai mengenali transfer ke diri sendiri."""
    names = set(get_setting(db, "owner_names", []))
    before = set(names)
    for m in GREETING_RX.finditer(text):
        n = re.sub(r"\s+", " ", m.group(1)).strip().upper()
        if 2 <= len(n.split()) <= 5 and not re.search(r"BAPAK|IBU|NASABAH|CUSTOMER|PELANGGAN|USER", n):
            names.add(n)
    if names != before:
        set_setting(db, "owner_names", sorted(names)[:20])
    return sorted(names)


def _is_own_name(name: str, owner_names: list[str]) -> bool:
    n = set(re.sub(r"[^A-Z ]", " ", (name or "").upper()).split())
    if len(n) < 2:
        return False
    for o in owner_names:
        w = set(o.split())
        if len(w & n) >= min(2, len(w)):
            return True
    return False


SOURCE_LINE_RX = re.compile(r"sumber\s*dana|source\s*of\s*fund|from\s*account|rekening\s*sumber|dari\s*rekening|"
                            r"pengirim|sender|^\s*(?:hello|halo|hai|hi|dear|yth)\b", re.I)
PHONE_RX = re.compile(r"(?:\+?62|0)8\d{7,11}")


def _ewallet_brand(r, text: str, sender_wallet) -> str:
    """Merek e-wallet TUJUAN (penerima), atau '' bila tujuannya bukan e-wallet."""
    who = " ".join(x for x in (r.recipient, r.merchant) if x)
    m = EWALLET_RX.search(who)
    if not m:
        for ln in text.splitlines():
            if TOPUP_RX.search(ln) and not SOURCE_LINE_RX.search(ln):
                m = EWALLET_RX.search(ln)
                if m:
                    break
    if not m and sender_wallet and sender_wallet[1] == "ewallet" and TOPUP_RX.search(text):
        return sender_wallet[0]
    if not m:
        return ""
    key = re.sub(r"\s+", " ", m.group(1).lower()).replace("coins", "").strip()
    return EWALLET_NAME.get(key, m.group(1))


def _own_person(segment: str, owner_names: list[str]) -> tuple[int, str] | None:
    """Cocokkan nama/nomor pemilik dana di teks bagian PENERIMA. Return (urutan orang, nama)."""
    digits = re.sub(r"\D", "", segment)
    for i, (name, cores) in enumerate(config.OWN_PEOPLE):
        if any(c and c in digits for c in cores) or _is_own_name(segment, [name]):
            return i, name
    if _is_own_name(segment, owner_names):
        return 0, owner_names[0] if owner_names else ""
    return None


def detect_internal(r, text: str, src_name: str, owner_names: list[str],
                    sender_wallet=None) -> tuple[str, str, str] | None:
    """Kenali PINDAH DANA. Return (nama_dompet_tujuan, jenis, alasan), atau None bila pembayaran biasa.

    Nomor HP hanya dicocokkan bila penerimanya e-wallet (VA toko seperti Tokopedia bisa memuat nomor HP)."""
    if CASHOUT_RX.search(text):
        return "Tunai", "cash", "tarik tunai"
    if CC_RX.search(text):
        return "Kartu Kredit", "credit", "pembayaran tagihan kartu kredit"
    if sender_wallet and sender_wallet[1] == "ewallet" and TOPUP_RX.search(text):
        # email "top up berhasil" dari e-wallet = sisi penerima top-up
        return "<-", "ewallet", f"top-up {sender_wallet[0]}"
    names = [n for n, _ in config.OWN_PEOPLE] + [n for n in owner_names if n not in [x for x, _ in config.OWN_PEOPLE]]
    # bagian penerima saja: buang baris sumber dana / sapaan (yang memuat nama kita sebagai PENGIRIM)
    rest = "\n".join(ln for ln in text.splitlines() if not SOURCE_LINE_RX.search(ln))
    brand = _ewallet_brand(r, text, sender_wallet)
    if brand and brand != src_name:
        who = _own_person(rest + "\n" + (r.recipient or ""), names)
        if who:
            idx, name = who
            dest = brand if idx == 0 else f"{brand} {name.split()[0].title()}"
            return dest, "ewallet", f"top-up {dest} milik sendiri"
        other = [p for p in PHONE_RX.findall(rest)]
        if other or (r.recipient and not EWALLET_RX.fullmatch(r.recipient.strip())):
            return None   # e-wallet orang lain = pengeluaran (kirim/bayar ke orang)
        if config.OWN_PEOPLE:
            return None   # nomor tujuan tidak terlihat: anggap pembayaran, pengguna bisa ubah di kartu
        return brand, "ewallet", f"top-up {brand}"
    if r.direction == "expense" and r.recipient:
        who = _own_person(r.recipient, names)
        if who:
            dest = ""
            for ln in text.splitlines():
                if re.search(r"bank\s*tujuan|beneficiary\s*bank|destination\s*bank|to\s*bank|bank\s*penerima", ln, re.I):
                    from .receipt_parser import _bank_in
                    hits = _bank_in(ln)
                    if hits:
                        dest = hits[0][1]
                        break
            if dest and who[0] > 0:
                dest = f"{dest} {who[1].split()[0].title()}"
            return dest, "bank", f"transfer ke rekening {who[1].title() or 'sendiri'}"
    if r.direction == "income" and r.sender:
        who = _own_person(r.sender, names)
        if who:   # uang MASUK dari rekening sendiri/pasangan: sumbernya rekening itu, tujuannya dompet penerima email
            return "<-", "bank", f"transfer masuk dari rekening {who[1].title() or 'sendiri'}"
    return None


def build_draft(db: DB, book: int, msg: dict) -> dict | None:
    from .categorizer import categorize
    from .ocr import extract_text
    from .receipt_parser import parse_receipt

    sender = str(msg.get("from") or "")
    subject = str(msg.get("subject") or "")
    body = _clean_text(str(msg.get("text") or msg.get("html") or ""))
    parts = [subject, body]
    for att in (msg.get("attachments") or [])[:2]:
        try:
            data = base64.b64decode(att.get("b64") or "")
            if data[:4] == b"%PDF" and len(data) < 4_000_000:
                parts.append(extract_text(data, att.get("name") or "lampiran.pdf", "application/pdf").text)
        except Exception as e:  # noqa: BLE001
            log.warning("Lampiran email tidak terbaca: %s", e)
    text = "\n".join(p for p in parts if p)
    owner_names = learn_names(db, text)
    r = parse_receipt(text)
    if not r.amount:
        return None
    sw = _sender_wallet(sender)
    src_name, src_kind = (sw if sw else ((r.bank, "ewallet" if r.bank in EWALLET_NAME.values() else "bank")
                                         if r.bank else ("", "")))
    try:
        d = r.date or datetime.fromisoformat(str(msg.get("date", ""))[:19]).date()
    except ValueError:
        d = r.date or date.today()

    draft = {"type": r.direction, "amount": r.amount, "fee": r.fee or 0, "date": d.isoformat(),
             "merchant": (r.recipient if r.direction == "expense" else r.sender) or r.merchant,
             "ref": r.ref_no, "from_name": src_name, "from_kind": src_kind, "to_name": "", "to_kind": "",
             "label": _label_of(sender), "subject": subject[:80], "reason": "", "notes": r.notes[:2],
             "category_id": None}
    internal = detect_internal(r, text, src_name, owner_names, sw)
    if internal:
        draft.update(type="transfer", to_name=internal[0], to_kind=internal[1], reason=internal[2])
        if internal[0] == "<-" or (sw and sw[1] == "ewallet" and r.direction == "income"):
            # sisi PENERIMA (transfer masuk / "top up berhasil" dari e-wallet): tujuan = dompet email ini,
            # sumbernya belum diketahui -> pengguna memilih di kartu
            draft.update(to_name=src_name, to_kind=src_kind or "bank", from_name="", from_kind="")
    if draft["type"] != "transfer":
        hint = " ".join([draft["merchant"] or "", r.memo, " ".join(n for n, _ in r.items[:8]), subject])
        draft["category_id"] = categorize(db, book, hint, draft["type"])[0]["id"]
    draft["note"] = _note(draft, r)
    draft["dup_of"] = _duplicate(db, book, draft)
    return draft


def _note(d: dict, r) -> str:
    if d["type"] == "transfer":
        return f"Pindah dana ke {d['to_name'] or 'rekening lain'}" + (f" ({d['reason']})" if d["reason"] else "")
    who = d["merchant"] or d["label"]
    items = ", ".join(n for n, _ in r.items[:3])
    return (f"{who} — {items}" if items else who)[:120]


def _duplicate(db: DB, book: int, d: dict) -> int | None:
    if d.get("image_hash"):
        row = db.q1("SELECT id FROM transactions WHERE user_id=? AND image_hash=?", (book, d["image_hash"]))
        if row:
            return row["id"]
    if d.get("ref"):
        row = db.q1("SELECT id FROM transactions WHERE user_id=? AND ref_no=?", (book, d["ref"]))
        if row:
            return row["id"]
    day = date.fromisoformat(d["date"])
    lo, hi = d["amount"] - 5000, d["amount"] + 5000      # selisih biaya admin
    row = db.q1("""SELECT id FROM transactions WHERE user_id=? AND type=? AND amount BETWEEN ? AND ?
                   AND date BETWEEN ? AND ? ORDER BY ABS(amount-?) LIMIT 1""",
                (book, d["type"], lo, hi, (day - timedelta(days=1)).isoformat(), (day + timedelta(days=1)).isoformat(),
                 d["amount"]))
    if row and (d["type"] == "transfer" or abs(_amount_of(db, row["id"]) - d["amount"]) < 1):
        return row["id"]
    return None


def _amount_of(db: DB, tx_id: int) -> float:
    row = db.q1("SELECT amount FROM transactions WHERE id=?", (tx_id,))
    return row["amount"] if row else 0


def draft_from_receipt(db: DB, book: int, r, text: str) -> dict | None:
    """Foto/PDF bukti yang ternyata PINDAH DANA (top-up, antar rekening sendiri) -> draft kartu yang sama
    dengan email. Return None bila bukan pindah dana (alur foto biasa yang dipakai)."""
    owner = learn_names(db, text)
    src = r.bank or ""
    kind = "ewallet" if src in EWALLET_NAME.values() else ("bank" if src else "")
    internal = detect_internal(r, text, src, owner, None)
    if not internal:
        return None
    d = {"type": "transfer", "amount": r.amount, "fee": r.fee or 0, "date": (r.date or date.today()).isoformat(),
         "merchant": r.recipient or r.merchant, "ref": r.ref_no, "from_name": src, "from_kind": kind,
         "to_name": internal[0], "to_kind": internal[1], "label": "Foto bukti", "subject": r.title[:80],
         "reason": internal[2], "notes": r.notes[:2], "category_id": None}
    if internal[0] == "<-":
        d.update(to_name=src, to_kind=kind or "bank", from_name="", from_kind="")
    d["note"] = f"Pindah dana ke {d['to_name'] or 'rekening lain'} ({d['reason']})"
    return d


def add_item(db: DB, tg_id: int, book: int, msg_id: str, draft: dict) -> dict:
    ensure_schema(db)
    draft["dup_of"] = draft.get("dup_of") or _duplicate(db, book, draft)
    db.run("INSERT OR REPLACE INTO inbox_items(msg_id,tg_id,book,status,draft) VALUES(?,?,?,'pending',?)",
           (msg_id, tg_id, book, json.dumps(draft)))
    return get_item(db, db.q1("SELECT id FROM inbox_items WHERE msg_id=?", (msg_id,))["id"])


# ============================================================ kartu Telegram
def card(db: DB, item: dict) -> tuple[str, list[list[dict]]]:
    from .utils import rupiah

    d = item["draft"]
    jenis = {"expense": "💸 Pengeluaran", "income": "💰 Pemasukan", "transfer": "🔁 Pindah dana"}[d["type"]]
    icon = "📷" if d.get("source") == "ocr" else "📧"
    lines = [f"{icon} <b>{html.escape(d['label'])}</b> · {html.escape(d['subject'])}",
             f"{jenis} <b>{rupiah(d['amount'])}</b>" + (f"  (+ admin {rupiah(d['fee'])})" if d.get("fee") else "")]
    src = _acc_label(db, item["book"], d, "from")
    if d["type"] == "transfer":
        lines.append(f"Dompet : {src} → {_acc_label(db, item['book'], d, 'to')}")
    else:
        lines.append(f"{'Ke' if d['type'] == 'expense' else 'Dari'}     : {html.escape(d['merchant'] or '-')}")
        cat = db.category(d["category_id"]) if d.get("category_id") else None
        lines.append(f"Dompet : {src} · Kategori: {cat['icon'] + ' ' + html.escape(cat['name']) if cat else '-'}")
    lines.append(f"Tanggal: {date.fromisoformat(d['date']):%d/%m/%Y}")
    if d.get("reason"):
        lines.append(f"ℹ️ Dikenali sebagai {html.escape(d['reason'])} (tidak dihitung pengeluaran)")
    if d.get("dup_of"):
        lines.append(f"⚠️ Sepertinya sudah tercatat (#{d['dup_of']}). Abaikan bila sama.")
    i = item["id"]
    kb = [[{"text": "✅ Simpan", "callback_data": f"ibx:ok:{i}"}, {"text": "❌ Abaikan", "callback_data": f"ibx:no:{i}"}]]
    if d["type"] == "transfer":
        row = [{"text": "💸 Bukan pindah dana", "callback_data": f"ibx:fl:{i}"}]
        if not (d.get("to_account_id") or d.get("to_name")):
            row.append({"text": "👛 Pilih tujuan", "callback_data": f"ibx:pt:{i}"})
        kb.append(row)
    else:
        kb.append([{"text": "🔁 Ini pindah dana", "callback_data": f"ibx:fl:{i}"}])
    kb[-1].append({"text": "👛 Dompet asal", "callback_data": f"ibx:pf:{i}"})
    return "\n".join(lines), kb


def _acc_label(db: DB, book: int, d: dict, side: str) -> str:
    acc_id = d.get(f"{side}_account_id")
    if acc_id:
        a = db.q1("SELECT name FROM accounts WHERE id=?", (acc_id,))
        if a:
            return html.escape(a["name"])
    name = d.get(f"{side}_name")
    if not name:
        return "❓ (pilih)"
    acc = _find_account(db, book, name)
    return html.escape(acc["name"]) if acc else f"{html.escape(name)} <i>(dompet baru)</i>"


def _find_account(db: DB, book: int, name: str):
    return db.bank_account(book, name) or db.account_by_name(book, name)


def resolve_account(db: DB, book: int, d: dict, side: str) -> int | None:
    if d.get(f"{side}_account_id"):
        return int(d[f"{side}_account_id"])
    name = d.get(f"{side}_name")
    if not name:
        return None
    acc = _find_account(db, book, name)
    if acc:
        return acc["id"]
    return db.add_account(book, name, d.get(f"{side}_kind") or "bank", 0)


# ============================================================ simpan item & kirim kartu
def get_item(db: DB, item_id: int) -> dict | None:
    ensure_schema(db)
    row = db.q1("SELECT * FROM inbox_items WHERE id=?", (item_id,))
    if not row:
        return None
    it = dict(row)
    it["draft"] = json.loads(it["draft"])
    return it


def update_draft(db: DB, item_id: int, draft: dict):
    db.run("UPDATE inbox_items SET draft=? WHERE id=?", (json.dumps(draft), item_id))


def save(db: DB, item: dict, actor: int) -> int:
    """Simpan transaksi dari item email. Return id transaksi."""
    from .book import ACTOR

    d, book = item["draft"], item["book"]
    src = resolve_account(db, book, d, "from")
    if not src:
        if d["type"] == "transfer":
            raise ValueError("Pilih dulu dompet asal (tombol 👛 Dompet asal)")
        src = (db.default_account(book) or {"id": None})["id"]
    token = ACTOR.set(actor)
    try:
        if d["type"] == "transfer":
            dst = resolve_account(db, book, d, "to")
            if not dst:
                raise ValueError("Pilih dulu dompet tujuan")
            tx_id = db.add_tx(book, "transfer", d["amount"], account_id=src, to_account_id=dst,
                              date_=date.fromisoformat(d["date"]), note=d["note"], merchant=d.get("merchant") or "",
                              source=d.get("source") or "email", ref_no=d.get("ref") or None,
                              receipt_path=d.get("receipt_path"), image_hash=d.get("image_hash"))
        else:
            tx_id = db.add_tx(book, d["type"], d["amount"], category_id=d.get("category_id"), account_id=src,
                              date_=date.fromisoformat(d["date"]), note=d["note"], merchant=d.get("merchant") or "",
                              source=d.get("source") or "email", ref_no=d.get("ref") or None,
                              receipt_path=d.get("receipt_path"), image_hash=d.get("image_hash"))
        if d.get("fee") and 0 < d["fee"] < 100_000:
            fee_cat = db.category_by_name(book, "Biaya Admin", "expense")
            db.add_tx(book, "expense", d["fee"], category_id=fee_cat["id"] if fee_cat else None, account_id=src,
                      date_=date.fromisoformat(d["date"]), note=f"Biaya admin {d['note'][:40]}", source="email")
    finally:
        ACTOR.reset(token)
    db.run("UPDATE inbox_items SET status='saved', tx_id=? WHERE id=?", (tx_id, item["id"]))
    return tx_id


def _send(chat_id: int, text: str, kb) -> bool:
    base = (config.TELEGRAM_BASE_URL or "https://api.telegram.org").rstrip("/")
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                                   "reply_markup": json.dumps({"inline_keyboard": kb}) if kb else ""}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{base}/bot{config.TOKEN}/sendMessage", data=data),
                                    timeout=20) as r:
            return json.loads(r.read().decode()).get("ok", False)
    except Exception as e:  # noqa: BLE001
        log.warning("Gagal mengirim kartu email ke Telegram: %s", e)
        return False


def receive(db: DB, tg_id: int, messages: list) -> dict:
    """Dipanggil oleh /api/inbox. Email yang sudah pernah diterima dilewati."""
    from .book import book_uid

    ensure_schema(db)
    book = book_uid(tg_id)
    fresh = []
    for m in messages[:50]:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or _h(json.dumps(m, sort_keys=True))[:32])[:120]
        if db.q1("SELECT 1 FROM inbox_items WHERE msg_id=?", (mid,)):
            continue
        db.run("INSERT INTO inbox_items(msg_id,tg_id,book,status,draft) VALUES(?,?,?,'reading','{}')", (mid, tg_id, book))
        fresh.append((mid, m))
    if fresh:
        threading.Thread(target=_process, args=(db, tg_id, book, fresh), daemon=True).start()
    return {"ok": True, "received": len(messages), "new": len(fresh)}


def _process(db: DB, tg_id: int, book: int, fresh: list):
    user = db.user(tg_id)
    chat = user["chat_id"] if user else None
    for mid, m in fresh:
        try:
            draft = build_draft(db, book, m)
        except Exception:  # noqa: BLE001
            log.exception("Email tidak terbaca: %s", m.get("subject"))
            draft = None
        if not draft:
            db.run("UPDATE inbox_items SET status='skipped', draft='{}' WHERE msg_id=?", (mid,))
            continue
        db.run("UPDATE inbox_items SET status='pending', draft=? WHERE msg_id=?", (json.dumps(draft), mid))
        item = get_item(db, db.q1("SELECT id FROM inbox_items WHERE msg_id=?", (mid,))["id"])
        if chat:
            text, kb = card(db, item)
            _send(chat, text, kb)

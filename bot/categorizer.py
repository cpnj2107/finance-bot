"""Kategorisasi otomatis berbasis aturan (tanpa LLM).

Urutan prioritas:
1. Pola hasil belajar dari koreksi pengguna (merchant_map).
2. Kata kunci kategori (yang terpanjang & paling spesifik menang).
3. Kategori cadangan (Lainnya / Pemasukan Lain).
"""
from __future__ import annotations

import re

from .db import DB

# Kata penanda PEMASUKAN, termasuk bentuk berimbuhan: dapat/mendapat/mendapatkan/didapat/dapetin, terima/menerima/
# diterima/nerima, dikasih/dikirimi/ditransfer, gajian, cair/pencairan, laku/terjual, ...
INCOME_HINTS = re.compile(
    r"\b(gaji|gajian|salary|payroll|upah|(?:men|di|ter)?dapat(?:kan|in)?|(?:di)?dapet(?:in)?|(?:me|di)?nerima|"
    r"terima|menerima|diterima|penerimaan|masuk|pemasukan|pendapatan|penghasilan|income|bonus|thr|komisi|"
    r"cashback|jualan|penjualan|menjual|terjual|laku|omzet|dibayar|bayaran|honor|honorarium|fee\s+jasa|dividen|"
    r"refund|pengembalian|dikembalikan|dikasih|dikirim(?:i|in)?|ditransfer(?:in)?|transferan|kiriman|"
    r"transfer\s+masuk|kredit\s+masuk|uang\s+masuk|cair|pencairan|dicairkan|untung|keuntungan|profit|"
    r"hadiah\s+dari|angpao|angpau|warisan|hibah|reimburse|reimbursement|klaim\s+cair)\b",
    re.I,
)
# Kata kerja PENGELUARAN yang jelas: bila muncul lebih dulu, transaksinya pengeluaran
# ("beli sepatu dapat diskon 50rb" = pengeluaran, "dapat uang dari jual motor" = pemasukan)
EXPENSE_HINTS = re.compile(
    r"\b(beli|membeli|dibeli|belanja|berbelanja|bayar|membayar|jajan|traktir|nraktir|sewa|cicil|nyicil|"
    r"isi\s+bensin|top\s*up|topup|kirim\s+ke|transfer\s+ke|tf\s+ke|donasi|sedekah|kasih\s+ke|ngasih)\b",
    re.I,
)


# Kata kunci UMUM: cocok hanya bila tak ada kata kunci lain yang lebih spesifik
# ("perawatan gigi" -> Kesehatan, "grab service fee" -> Transportasi, "service 150rb" -> Maintenance).
GENERIC_KEYWORDS = {"service", "servis", "perawatan", "perbaikan", "maintenance", "maintenence", "pemeliharaan",
                    "reparasi"}
# Benda/bagian rumah: perbaikan & perawatan rumah tetap di kategori Rumah, bukan Maintenance.
HOUSE_NOUNS = re.compile(
    r"(?<![a-z0-9])(rumah(?! (?:sakit|makan|bersalin|duka|ibadah))|atap|genteng|plafon|plafond|pagar|taman|kolam|"
    r"pompa air|toren|tandon|pipa|ledeng|keran|kran|keramik|lantai|dinding|tembok|dapur|kamar mandi|wc|kloset|"
    r"closet|talang|kanopi|teralis|pintu|jendela|kusen|septic ?tank|sumur|instalasi listrik|korsleting|bocor|"
    r"rembes)(?![a-z0-9])")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9&.\- ]", " ", (s or "").lower())).strip()


def guess_type(text: str) -> str:
    t = text.strip()
    if t.startswith("+"):
        return "income"
    if t.startswith("-"):
        return "expense"
    inc = INCOME_HINTS.search(t)
    if not inc:
        return "expense"
    exp = EXPENSE_HINTS.search(t)
    return "expense" if exp and exp.start() < inc.start() else "income"


def categorize(db: DB, user_id: int, text: str, type_: str = "expense", extra: str = ""):
    """Return (category_row, confidence 0..1, matched_keyword)."""
    hay = " " + _norm(f"{text} {extra}") + " "

    # 1) pola belajar
    best = None
    for row in db.learned(user_id):
        kw = row["keyword"]
        if f" {kw} " in hay or (len(kw) >= 5 and kw in hay):
            cat = db.category(row["category_id"])
            if cat and cat["type"] == type_:
                if best is None or len(kw) > len(best[1]):
                    best = (cat, kw)
    if best:
        return best[0], 0.95, best[1]

    # 2) kata kunci
    best_score, best_cat, best_kw, generic_hit = 0, None, "", False
    for cat in db.categories(user_id, type_):
        for kw in (cat["keywords"] or "").split(","):
            kw = kw.strip().lower()
            if not kw:
                continue
            if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", hay):
                generic_hit = generic_hit or kw in GENERIC_KEYWORDS
                score = 1 if kw in GENERIC_KEYWORDS else len(kw) + (3 if " " in kw else 0)
                if score > best_score:
                    best_score, best_cat, best_kw = score, cat, kw
    if best_cat and (best_cat["name"] == "Maintenance" or generic_hit) and HOUSE_NOUNS.search(hay):
        rumah = next((c for c in db.categories(user_id, type_) if c["name"] == "Rumah"), None)
        if rumah:
            best_cat = rumah
    if best_cat:
        conf = min(0.9, 0.5 + best_score / 20)
        return best_cat, conf, best_kw

    return db.fallback_category(user_id, type_), 0.2, ""


def learn_from(db: DB, user_id: int, text: str, merchant: str, category_id: int):
    """Simpan pola agar transaksi serupa otomatis masuk kategori yang sama."""
    key = _norm(merchant) or _norm(text)
    # buang angka & kata umum supaya pola lebih bersih
    key = re.sub(r"\b\d+[a-z]*\b", " ", key)
    key = re.sub(r"\b(beli|bayar|buat|untuk|di|ke|dan|yg|yang|the|pt|cv|tbk)\b", " ", key)
    key = re.sub(r"\s+", " ", key).strip()
    if key:
        db.learn(user_id, " ".join(key.split()[:4]), category_id)

"""Kategorisasi otomatis berbasis aturan (tanpa LLM).

Urutan prioritas:
1. Pola hasil belajar dari koreksi pengguna (merchant_map).
2. Kata kunci kategori (yang terpanjang & paling spesifik menang).
3. Kategori cadangan (Lainnya / Pemasukan Lain).
"""
from __future__ import annotations

import re

from .db import DB

INCOME_HINTS = re.compile(
    r"\b(gaji|salary|payroll|terima|diterima|dapat|dapet|masuk|pemasukan|income|bonus|thr|komisi|cashback|"
    r"jualan|penjualan|omzet|dibayar|bayaran|honor|honorarium|dividen|refund|pengembalian|transfer masuk|"
    r"kredit masuk|uang masuk)\b",
    re.I,
)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9&.\- ]", " ", (s or "").lower())).strip()


def guess_type(text: str) -> str:
    t = text.strip()
    if t.startswith("+"):
        return "income"
    if t.startswith("-"):
        return "expense"
    return "income" if INCOME_HINTS.search(t) else "expense"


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
    best_score, best_cat, best_kw = 0, None, ""
    for cat in db.categories(user_id, type_):
        for kw in (cat["keywords"] or "").split(","):
            kw = kw.strip().lower()
            if not kw:
                continue
            if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", hay):
                score = len(kw) + (3 if " " in kw else 0)
                if score > best_score:
                    best_score, best_cat, best_kw = score, cat, kw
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

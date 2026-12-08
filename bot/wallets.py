"""Pemilihan dompet otomatis untuk bukti transaksi (dipakai bot Telegram & aplikasi web)."""
from __future__ import annotations

import re

from .db import DB
from .receipt_parser import EWALLETS


def choose_account(db: DB, uid: int, r, caption: str = "") -> tuple[int | None, dict | None, str]:
    """Tentukan dompet untuk bukti yang dibaca OCR.

    Return (account_id, dompet_baru, alasan). dompet_baru = {"name","kind"} bila dompet perlu dibuat saat disimpan.
    Urutan: @caption > pilihan yang pernah diingat untuk bank itu > dompet bernama sama > dompet baru (bila
    jelas non-tunai) > tunai (struk bayar tunai) > dompet non-tunai (transfer/QRIS/invoice) > default."""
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

"""Ingatan nama toko per pengguna.

Kepala struk (nama + alamat toko) dijadikan "sidik jari". Saat pengguna mengoreksi nama toko/catatan sebuah
transaksi dari foto, sidik jari itu disimpan bersama nama yang benar. Struk berikutnya dari toko yang sama
(meski hasil OCR sedikit berbeda) otomatis memakai nama tersebut.
"""
from __future__ import annotations

from difflib import SequenceMatcher

from .db import DB
from .receipt_parser import header_signature

MIN_RATIO = 0.82


def ensure_schema(db: DB) -> None:
    db.conn.execute("""CREATE TABLE IF NOT EXISTS merchant_alias (
        user_id INTEGER NOT NULL, sig TEXT NOT NULL, name TEXT NOT NULL, hits INTEGER NOT NULL DEFAULT 1,
        updated TEXT NOT NULL DEFAULT (datetime('now')), PRIMARY KEY (user_id, sig))""")
    db.conn.commit()


def find(db: DB, uid: int, sig: str) -> str:
    if not sig:
        return ""
    ensure_schema(db)
    best, best_r = "", 0.0
    for r in db.q("SELECT sig, name FROM merchant_alias WHERE user_id=? ORDER BY hits DESC LIMIT 500", (uid,)):
        ratio = 1.0 if r["sig"] == sig else SequenceMatcher(None, r["sig"], sig).ratio()
        if ratio > best_r:
            best, best_r = r["name"], ratio
    return best if best_r >= MIN_RATIO else ""


def learn(db: DB, uid: int, sig: str, name: str) -> None:
    name = (name or "").strip()[:60]
    if not sig or len(sig) < 6 or not name:
        return
    ensure_schema(db)
    with db.tx() as c:
        c.execute("INSERT INTO merchant_alias(user_id,sig,name) VALUES(?,?,?) ON CONFLICT(user_id,sig) DO UPDATE "
                  "SET name=excluded.name, hits=hits+1, updated=datetime('now')", (uid, sig, name))


def apply(db: DB, uid: int, r, text: str) -> str:
    """Pakai nama toko yang pernah dikoreksi pengguna. Return sidik jari (untuk dipelajari saat disimpan)."""
    if getattr(r, "doc_type", "") == "transfer":
        return ""
    sig = header_signature(text or "")
    name = find(db, uid, sig)
    if name:
        r.merchant = name
    return sig


def learn_from_tx(db: DB, uid: int, tx_id: int, new_note: str) -> None:
    """Catatan transaksi dari foto struk diubah pengguna -> ingat sebagai nama toko itu."""
    t = db.q1("SELECT type, source, raw_text FROM transactions WHERE id=? AND user_id=?", (tx_id, uid))
    if not t or t["type"] == "transfer" or t["source"] != "ocr" or not t["raw_text"]:
        return
    if (new_note or "").lower().startswith("transfer"):
        return
    learn(db, uid, header_signature(t["raw_text"]), new_note)

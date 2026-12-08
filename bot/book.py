"""Buku keuangan bersama: beberapa akun Telegram (mis. suami & istri) mencatat ke SATU buku.

Bila SHARED_BOOK=1 (bawaan) dan ALLOWED_USER_IDS berisi lebih dari satu ID, semua ID itu memakai buku
milik ID PERTAMA di daftar (pemilik buku). Saldo, budget, laporan, dan aplikasi web jadi sama untuk semuanya.
Setiap transaksi tetap mencatat siapa yang memasukkannya (kolom entered_by).

Set SHARED_BOOK=0 di .env bila tiap orang ingin buku terpisah.
"""
from __future__ import annotations

import contextvars
import logging

from . import config

log = logging.getLogger("financebot.book")

# siapa (ID Telegram) yang sedang mencatat — diisi oleh guard Telegram, dibaca db.add_tx
ACTOR: contextvars.ContextVar[int | None] = contextvars.ContextVar("financebot_actor", default=None)


def owner() -> int | None:
    if config.SHARED_BOOK and len(config.ALLOWED_USER_ID_LIST) > 1:
        return config.ALLOWED_USER_ID_LIST[0]
    return None


def book_uid(telegram_id: int) -> int:
    """ID buku yang dipakai oleh akun Telegram ini."""
    o = owner()
    return o if (o is not None and telegram_id in config.ALLOWED_USER_IDS) else telegram_id


def members(db, book: int) -> list:
    """Semua pengguna (baris tabel users) yang memakai buku ini — untuk pengingat & notifikasi."""
    return [u for u in db.all_users() if book_uid(u["id"]) == book]


def merge_members(db) -> int:
    """Pindahkan data yang terlanjur dicatat anggota (sebelum buku bersama aktif) ke buku pemilik.

    Kategori & dompet dicocokkan lewat nama (dibuat bila belum ada). Aman dijalankan berulang.
    Return jumlah transaksi yang dipindahkan."""
    o = owner()
    if o is None:
        return 0
    if not db.user(o):
        db.ensure_user(o, "", None)
    moved = 0
    for uid in config.ALLOWED_USER_ID_LIST[1:]:
        if not db.user(uid):
            continue
        n_tx = db.q1("SELECT COUNT(*) n FROM transactions WHERE user_id=?", (uid,))["n"]
        extra = sum(db.q1(f"SELECT COUNT(*) n FROM {t} WHERE user_id=?", (uid,))["n"]
                    for t in ("goals", "debts", "recurring"))
        if not n_tx and not extra:
            continue
        with db.tx() as c:
            # kategori
            cat_map = {}
            for r in c.execute("SELECT * FROM categories WHERE user_id=?", (uid,)).fetchall():
                tgt = c.execute("SELECT id FROM categories WHERE user_id=? AND name=? AND type=?",
                                (o, r["name"], r["type"])).fetchone()
                if tgt:
                    cat_map[r["id"]] = tgt["id"]
                else:
                    cur = c.execute("INSERT INTO categories(user_id,name,type,icon,keywords) VALUES(?,?,?,?,?)",
                                    (o, r["name"], r["type"], r["icon"], r["keywords"]))
                    cat_map[r["id"]] = cur.lastrowid
            # dompet (saldo awal digabung)
            acc_map = {}
            for r in c.execute("SELECT * FROM accounts WHERE user_id=?", (uid,)).fetchall():
                tgt = c.execute("SELECT id FROM accounts WHERE user_id=? AND lower(name)=lower(?)",
                                (o, r["name"])).fetchone()
                if tgt:
                    acc_map[r["id"]] = tgt["id"]
                    if r["initial_balance"]:
                        c.execute("UPDATE accounts SET initial_balance=initial_balance+? WHERE id=?",
                                  (r["initial_balance"], tgt["id"]))
                else:
                    cur = c.execute("INSERT INTO accounts(user_id,name,kind,initial_balance,archived) VALUES(?,?,?,?,?)",
                                    (o, r["name"], r["kind"], r["initial_balance"], r["archived"]))
                    acc_map[r["id"]] = cur.lastrowid
                c.execute("UPDATE accounts SET initial_balance=0 WHERE id=?", (r["id"],))

            def m(mp, v):
                return mp.get(v, v) if v is not None else None

            for r in c.execute("SELECT id, category_id, account_id, to_account_id, entered_by FROM transactions "
                               "WHERE user_id=?", (uid,)).fetchall():
                c.execute("UPDATE transactions SET user_id=?, category_id=?, account_id=?, to_account_id=?, "
                          "entered_by=? WHERE id=?",
                          (o, m(cat_map, r["category_id"]), m(acc_map, r["account_id"]),
                           m(acc_map, r["to_account_id"]), r["entered_by"] or uid, r["id"]))
                moved += 1
            for r in c.execute("SELECT id, category_id FROM tx_items WHERE user_id=?", (uid,)).fetchall():
                c.execute("UPDATE tx_items SET user_id=?, category_id=? WHERE id=?",
                          (o, m(cat_map, r["category_id"]), r["id"]))
            for r in c.execute("SELECT id, category_id, account_id FROM recurring WHERE user_id=?", (uid,)).fetchall():
                c.execute("UPDATE recurring SET user_id=?, category_id=?, account_id=? WHERE id=?",
                          (o, m(cat_map, r["category_id"]), m(acc_map, r["account_id"]), r["id"]))
            c.execute("UPDATE goals SET user_id=? WHERE user_id=?", (o, uid))
            c.execute("UPDATE debts SET user_id=? WHERE user_id=?", (o, uid))
            for r in c.execute("SELECT * FROM budgets WHERE user_id=?", (uid,)).fetchall():
                c.execute("INSERT OR IGNORE INTO budgets(user_id,category_id,amount) VALUES(?,?,?)",
                          (o, m(cat_map, r["category_id"]), r["amount"]))
            c.execute("DELETE FROM budgets WHERE user_id=?", (uid,))
            for r in c.execute("SELECT * FROM merchant_map WHERE user_id=?", (uid,)).fetchall():
                c.execute("INSERT OR IGNORE INTO merchant_map(user_id,keyword,category_id,hits) VALUES(?,?,?,?)",
                          (o, r["keyword"], m(cat_map, r["category_id"]), r["hits"]))
            c.execute("DELETE FROM merchant_map WHERE user_id=?", (uid,))
            for r in c.execute("SELECT * FROM bank_map WHERE user_id=?", (uid,)).fetchall():
                c.execute("INSERT OR IGNORE INTO bank_map(user_id,bank,account_id) VALUES(?,?,?)",
                          (o, r["bank"], m(acc_map, r["account_id"])))
            c.execute("DELETE FROM bank_map WHERE user_id=?", (uid,))
        log.info("Buku bersama: data pengguna %s digabung ke buku %s (%d transaksi)", uid, o, n_tx)
    return moved

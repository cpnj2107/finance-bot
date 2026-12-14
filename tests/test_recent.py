"""Transaksi terakhir di Beranda: urut waktu dicatat, jumlah barang, sumber web."""
import tempfile
from datetime import date

import tests.simulate as sim  # noqa: F401  (menyiapkan env)

UID = 556


def _db():
    from bot.db import DB
    d = DB(tempfile.mktemp(suffix=".db"))
    d.ensure_user(UID, "Uji", UID)
    return d


def test_recent_order_items_and_filter():
    from bot.web import recent
    db = _db()
    cat = db.category_by_name(UID, "Belanja Harian", "expense")["id"]
    a = db.add_tx(UID, "expense", 50_000, category_id=cat, date_=date(2026, 12, 10), note="lama dicatat duluan")
    b = db.add_tx(UID, "expense", 186_400, category_id=cat, date_=date(2026, 12, 1), merchant="Indomaret", source="ocr")
    db.add_items(b, UID, [("Minyak 2L", 38_900), ("Beras 5kg", 74_500)])
    c = db.add_tx(UID, "income", 750_000, date_=date(2026, 12, 12), note="bonus")
    r = recent(db, UID, {"limit": "2"})
    ids = [t["id"] for t in r["rows"]]
    assert ids == [c, b] and r["has_more"]          # urut terakhir dicatat, bukan tanggal transaksi
    row_b = r["rows"][1]
    assert row_b["n_items"] == 2 and row_b["source"] == "ocr"
    assert row_b["created_at"] and len(row_b["created_at"]) == 16
    only_out = recent(db, UID, {"type": "expense"})
    assert [t["id"] for t in only_out["rows"]] == [b, a] and not only_out["has_more"]


def test_web_created_tx_marked_web():
    from bot import webapi
    db = _db()
    acc = db.default_account(UID) or db.q1("SELECT id FROM accounts WHERE user_id=?", (UID,))
    res = webapi.create_tx(db, UID, {"type": "expense", "amount": 25_000, "note": "makan siang", "account_id": acc["id"]})
    assert res["tx"]["source"] == "web"

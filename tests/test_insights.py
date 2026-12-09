"""Insight Beranda: harga barang, kategori yang naik/turun, dan laju budget."""
import tempfile
from datetime import date

import pytest

import tests.simulate as sim  # noqa: F401  (menyiapkan env)

UID = 555
REF = date(2026, 12, 9)


@pytest.fixture()
def db():
    from bot.db import DB
    d = DB(tempfile.mktemp(suffix=".db"))
    d.ensure_user(UID, "Uji", UID)
    return d


def _cat(db, name):
    return db.category_by_name(UID, name, "expense")["id"]


def test_norm_item():
    from bot.insights import _same_item, norm_item
    assert norm_item("MINYAK GORENG BIMOLI 2 LTR") == "minyak goreng bimoli 2l"
    assert norm_item("Minyak Goreng Bimoli 2L") == "minyak goreng bimoli 2l"
    assert norm_item("Beras Pandan Wangi 5 Kg ×2") == "beras pandan wangi 5kg"
    assert norm_item("Susu UHT 1.5 liter") == "susu uht 1.5l"
    assert _same_item("minyak goreng 2l", "minyak grg 2l")
    assert not _same_item("beras pandan 5kg", "beras pandan 2kg")


def test_price_changes(db):
    from bot.insights import price_changes
    cat = _cat(db, "Belanja Harian")
    t1 = db.add_tx(UID, "expense", 118_000, category_id=cat, date_=date(2026, 10, 14), merchant="Indomaret")
    db.add_items(t1, UID, [("MINYAK GORENG 2 LTR", 35_500), ("BERAS 5 KG", 82_000), ("PERMEN", 500)])
    t2 = db.add_tx(UID, "expense", 150_000, category_id=cat, date_=date(2026, 12, 8), merchant="Indomaret Cilodong")
    db.add_items(t2, UID, [("Minyak Goreng 2L", 38_900), ("Beras 5kg", 74_500), ("Telur 1 kg ×2", 62_000)])

    res = price_changes(db, UID, REF)
    by = {p["name"]: p for p in res}
    assert by["Minyak Goreng 2L"]["before"] == 35_500 and by["Minyak Goreng 2L"]["pct"] == 9.6
    assert by["Minyak Goreng 2L"]["before_month"] == "Oktober"
    assert by["Beras 5kg"]["diff"] == -7_500
    assert "Permen" not in str(res)       # di bawah Rp1.000 diabaikan
    assert "Telur 1 kg" not in by           # tidak ada pembelian sebelumnya
    assert res[0]["name"] == "Minyak Goreng 2L"   # perubahan persen terbesar di depan


def test_category_changes_and_home(db):
    from bot.insights import home
    makan = _cat(db, "Makan & Minum")
    db.add_tx(UID, "expense", 200_000, category_id=makan, date_=date(2026, 11, 3))
    db.add_tx(UID, "expense", 320_000, category_id=makan, date_=date(2026, 12, 3))
    db.add_tx(UID, "expense", 999_000, category_id=makan, date_=date(2026, 11, 20))   # di luar hari 1..9
    out = home(db, UID, REF, [])
    c = out["categories"][0]
    assert c["name"] == "Makan & Minum" and c["diff"] == 120_000 and c["pct"] == 60
    assert out["highlight"]["label"] == "Naik paling tajam"
    assert any(n["kind"] == "up" and "naik 60%" in n["text"] for n in out["notes"])


def test_pace(db):
    from bot.insights import pace
    makan = _cat(db, "Makan & Minum")
    db.add_tx(UID, "expense", 2_415_000, category_id=makan, date_=date(2026, 12, 5))
    budgets = [{"is_total": True, "amount": 8_000_000, "ratio": 0.3, "name": "Total", "remaining": 0}]
    p = pace(db, UID, REF, True, budgets)
    assert p["day"] == 9 and p["days"] == 31 and p["left_days"] == 23
    assert round(p["ideal"]) == 2_322_581 and p["remaining"] == 5_585_000
    assert round(p["per_day_left"]) == round(5_585_000 / 23)
    none = pace(db, UID, REF, True, [])
    assert none["budget"] is None and "per_day_left" not in none

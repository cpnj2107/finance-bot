"""S1 cek silang total, S4 voting OCR, S2 pecah per kategori, S3 rincian barang, N2 tanya bahasa biasa."""
import asyncio
import json
import os
import sqlite3
from datetime import date
from pathlib import Path

import pytest

import tests.simulate as sim
from bot import ask, config, split
from bot.db import DB
from bot.ocr import OCRResult
from bot.receipt_parser import parse_ocr, parse_receipt

SAMPLES = Path(__file__).parent / "samples"

STRUK = """SWALAYAN CONTOH JAYA
11-05-19 (08:35:01) No:0018
DESKRIPSI QTY HARGA TOTAL
MILO RTD115 2 2,490 4,980
KINDER JOY F/BOYS 1 12,490 12,490
BANGO KECAP MANIS 1 16,990 16,990
PEPSODENT PASTA/G 1 14,290 14,290
LUX B/W SOFT ROSE 1 22,590 22,590
RINSO MATIC T/LOA 1 25,090 25,090
DOWNY KONS.F/PINK 1 27,890 27,890
Sub Total (Termasuk PPN) : {sub}
Pembayaran-BCA (DEBIT) :
1234-56**-****-1111 {paid}
"""


def test_payment_line_cross_check():
    r = parse_receipt(STRUK.format(sub="181,190", paid="151,190"))
    assert r.amount in (181190, 151190)
    assert set([r.amount] + r.alternatives) == {181190, 151190}
    assert any("berbeda" in n for n in r.notes)
    ok = parse_receipt(STRUK.format(sub="151,190", paid="151,190"))
    assert ok.amount == 151190 and not ok.alternatives
    assert ("Milo Rtd115 ×2", 4980) in ok.items          # kolom QTY HARGA tidak ikut ke nama barang
    assert ("Pepsodent Pasta/G", 14290) in ok.items


def test_ocr_voting_picks_majority():
    good, bad = STRUK.format(sub="151,190", paid="151,190"), STRUK.format(sub="181,190", paid="181,190")
    res = OCRResult(text=bad, confidence=70, image_hash="h", method="x",
                    variants=[(good, 60, "a"), (good, 55, "b"), (bad, 70, "c"), (good, 50, "d"), (bad, 40, "e")],
                    size=(313, 418), low_res=True)
    r = parse_ocr(res)
    assert r.amount == 151190 and r.alternatives == [181190]
    assert any("resolusi rendah" in n for n in r.notes)


@pytest.fixture()
def db(tmp_path):
    d = DB(tmp_path / "f.db")
    d.ensure_user(1, "Budi Santoso", 1)
    return d


def test_split_plan_sums_to_total(db):
    items = [("Milo Rtd115 ×2", 4980), ("Kinder Joy", 12490), ("Pepsodent Pasta/G", 14290), ("Lux Soft Rose", 22590),
             ("Rinso Matic", 25090), ("Downy Kons", 27890), ("Xyzabc", 5000)]
    main = db.category_by_name(1, "Belanja Harian")["id"]
    pl = split.plan(db, 1, items, 150000, main)
    names = {g["name"]: g for g in pl["groups"]}
    assert {"Makan & Minum", "Perawatan Diri", "Belanja Harian"} <= set(names)
    assert sum(g["amount"] for g in pl["groups"]) == 150000
    assert names["Belanja Harian"]["rest"] > 0                       # barang tak terbaca -> kategori utama
    over = split.plan(db, 1, items, 90000, main)                     # jumlah barang > total -> proporsional
    assert sum(g["amount"] for g in over["groups"]) == 90000 and "proporsional" in over["note"]


def test_migration_adds_personal_care(tmp_path):
    path = tmp_path / "old.db"
    d = DB(path)
    d.ensure_user(1, "A", 1)
    d.conn.execute("DELETE FROM categories WHERE name='Perawatan Diri'")
    d.conn.execute("UPDATE categories SET keywords='belanja,sabun,sampo,odol,beras' WHERE name='Belanja Harian'")
    d.conn.execute("PRAGMA user_version=1")
    d.conn.commit()
    d2 = DB(path)
    assert d2.category_by_name(1, "Perawatan Diri", "expense")
    kws = d2.category_by_name(1, "Belanja Harian", "expense")["keywords"].split(",")
    assert "sabun" not in kws and "beras" in kws and "rinso" in kws
    from bot.categorizer import categorize
    assert categorize(d2, 1, "sabun lifebuoy", "expense")[0]["name"] == "Perawatan Diri"


# ------------------------------------------------------------------ alur Telegram (simulator)
@pytest.fixture()
def app_env(tmp_path, monkeypatch):
    from bot import handlers as h
    monkeypatch.setattr(config, "TOKEN", "123:FAKE")
    monkeypatch.setattr(config, "ALLOWED_USER_ID_LIST", [])
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    monkeypatch.setattr(config, "OWN_PEOPLE", [])
    monkeypatch.setattr(config, "RECEIPT_DIR", tmp_path / "r")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "finance.db")
    d = DB(tmp_path / "finance.db")
    monkeypatch.setattr(h, "db", d)
    import bot.inbox_bot as ib
    monkeypatch.setattr(ib, "db", d)
    sim.LOG.clear()
    return d


def _texts():
    return [p.get("text", "") for ep, p in sim.LOG if ep in ("sendMessage", "editMessageText")]


def _buttons():
    for ep, p in reversed(sim.LOG):
        kb = p.get("reply_markup")
        if kb:
            kb = json.loads(kb) if isinstance(kb, str) else kb if isinstance(kb, dict) else kb.to_dict()
            return [b for row in kb.get("inline_keyboard", []) for b in row]
    return []


def _cb(prefix):
    for b in _buttons():
        if b.get("callback_data", "").startswith(prefix):
            return b["callback_data"]
    raise AssertionError(f"tombol {prefix} tidak ada: {_buttons()}")


def test_receipt_flow_choose_total_split_items(app_env, monkeypatch):
    from telegram import Update

    from bot import handlers as h
    from bot.main import build_app
    d = app_env
    text = STRUK.format(sub="181,190", paid="151,190")
    monkeypatch.setattr(h, "extract_text", lambda data, fname="", mime="": OCRResult(
        text=text, confidence=80, image_hash="abc123", method="t"))

    async def run():
        app = build_app(request=(sim.FakeRequest(), sim.FakeRequest()))
        await app.initialize()
        send = lambda u: app.process_update(Update.de_json(u, app.bot))  # noqa: E731
        await send(sim.upd(text="/start"))
        await send(sim.upd(photo=SAMPLES / "struk_indomaret.jpg"))
        card = _texts()[-1]
        assert "Barang terdeteksi (7)" in card and "berbeda" in card
        labels = [b["text"] for b in _buttons()]
        assert any("151.190" in x for x in labels) and any("181.190" in x for x in labels)
        # S1: pilih 151.190
        pick = next(b["callback_data"] for b in _buttons() if "151.190" in b["text"])
        await send(sim.upd(cb=pick))
        assert "Total dipilih: Rp151.190" in _texts()[-1]
        # S2: pecah per kategori -> pratinjau -> simpan
        await send(sim.upd(cb=_cb("px:")))
        prev = _texts()[-1]
        assert "Pecah struk Rp151.190" in prev and "Perawatan Diri" in prev and "Makan" in prev
        await send(sim.upd(cb=_cb("pxs:")))
        rows = d.q("SELECT id, amount, category_id FROM transactions ORDER BY id")
        assert len(rows) >= 3 and sum(r["amount"] for r in rows) == 151190
        n_items = d.q1("SELECT COUNT(*) n FROM tx_items")["n"]
        assert n_items == 7
        assert d.q("SELECT image_hash FROM transactions WHERE image_hash IS NOT NULL")[0]["image_hash"] == "abc123"
        # S3: rincian barang
        await send(sim.upd(cb=_cb("ti:")))
        assert "Rincian barang" in _texts()[-1]
        # hapus transaksi -> rinciannya ikut terhapus
        first = rows[0]["id"]
        cnt = d.item_count(first)
        d.delete_tx(first, rows[0]["id"] and d.q1("SELECT user_id FROM transactions WHERE id=?", (first,))["user_id"])
        assert d.q1("SELECT COUNT(*) n FROM tx_items")["n"] == n_items - cnt
        await app.shutdown()

    asyncio.run(run())


def test_receipt_simple_save_keeps_items(app_env, monkeypatch):
    from telegram import Update

    from bot import handlers as h
    from bot.main import build_app
    d = app_env
    monkeypatch.setattr(h, "extract_text", lambda data, fname="", mime="": OCRResult(
        text=STRUK.format(sub="151,190", paid="151,190"), confidence=80, image_hash="def456", method="t"))

    async def run():
        app = build_app(request=(sim.FakeRequest(), sim.FakeRequest()))
        await app.initialize()
        send = lambda u: app.process_update(Update.de_json(u, app.bot))  # noqa: E731
        await send(sim.upd(text="/start"))
        await send(sim.upd(photo=SAMPLES / "struk_indomaret.jpg"))
        assert not any(b["callback_data"].startswith("pv:") for b in _buttons())   # total pasti -> tanpa pilihan
        await send(sim.upd(cb=_cb("ps:")))
        t = d.q1("SELECT id, amount FROM transactions")
        assert t["amount"] == 151190 and d.item_count(t["id"]) == 7
        assert "Rincian" in _texts()[-1]
        await app.shutdown()

    asyncio.run(run())


# ------------------------------------------------------------------ N2 tanya
def test_is_question():
    assert ask.is_question("berapa habis buat kopi bulan ini")
    assert ask.is_question("kopi?")
    assert ask.is_question("total makan bulan lalu", has_amount=False)
    assert not ask.is_question("total belanja 250rb", has_amount=True)
    assert not ask.is_question("makan siang 25rb", has_amount=True)
    assert not ask.is_question("cek kesehatan 150rb", has_amount=True)
    assert ask.is_question("transaksi di atas 100 ribu bulan ini", has_amount=True)


def test_answers(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_USER_ID_LIST", [1, 2])
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", {1, 2})
    d = DB(tmp_path / "a.db")
    d.ensure_user(1, "Budi Santoso", 1)
    d.ensure_user(2, "Sari Dewi", 2, with_defaults=False)
    ref = date(2026, 12, 9)
    cat = lambda n: d.category_by_name(1, n)["id"]  # noqa: E731
    d.add_tx(1, "expense", 25000, category_id=cat("Makan & Minum"), date_=date(2026, 12, 2), note="kopi kenangan", entered_by=1)
    d.add_tx(1, "expense", 48000, category_id=cat("Makan & Minum"), date_=date(2026, 12, 5), note="kopi starbucks", entered_by=2)
    d.add_tx(1, "expense", 31000, category_id=cat("Makan & Minum"), date_=date(2026, 11, 4), note="kopi", entered_by=1)
    d.add_tx(1, "expense", 800000, category_id=cat("Belanja Harian"), date_=date(2026, 11, 20), note="belanja bulanan", entered_by=2)
    d.add_tx(1, "income", 5000000, category_id=cat("Gaji"), date_=date(2026, 12, 1), note="gaji", entered_by=1)
    t = d.add_tx(1, "expense", 100000, category_id=cat("Belanja Harian"), date_=date(2026, 12, 8), note="Superindo", entered_by=2)
    d.add_items(t, 1, [("Rinso Matic", 25090), ("Kopi Kapal Api", 15000)])
    a = lambda q: ask.answer(d, 1, 1, q, ref)  # noqa: E731
    out = a("berapa habis buat kopi bulan ini?")
    assert "Rp88.000" in out and "1 barang" in out
    assert "Rp148.000" in a("pengeluaran istri bulan ini?")
    top = a("transaksi terbesar november")
    assert top.index("800.000") < top.index("31.000")
    assert "Rp31.000" in a("total makan bulan lalu")
    assert "Rp5.000.000" in a("pemasukan bulan ini?")
    assert "Belanja Harian" in a("kategori paling boros bulan ini?")
    assert "Sisa" in a("berapa hemat bulan ini?")
    assert "Rp25.090" in a("berapa habis buat rinso?")
    assert "2 kali" in a("berapa kali beli kopi bulan ini?")


def test_question_via_chat_not_recorded(app_env):
    from telegram import Update

    from bot.main import build_app
    d = app_env

    async def run():
        app = build_app(request=(sim.FakeRequest(), sim.FakeRequest()))
        await app.initialize()
        send = lambda u: app.process_update(Update.de_json(u, app.bot))  # noqa: E731
        await send(sim.upd(text="/start"))
        await send(sim.upd(text="kopi 20rb"))
        await send(sim.upd(text="berapa habis buat kopi bulan ini?"))
        assert "Rp20.000" in _texts()[-1]
        await send(sim.upd(text="transaksi di atas 10 ribu bulan ini"))
        assert "Daftar transaksi" in _texts()[-1]
        await send(sim.upd(text="total belanja 250rb"))            # catatan transaksi, bukan pertanyaan
        await send(sim.upd(text="/tanya"))
        assert "Tanya keuangan" in _texts()[-1]
        await app.shutdown()

    asyncio.run(run())
    assert d.q1("SELECT COUNT(*) n FROM transactions")["n"] == 2


# ------------------------------------------------------------------ struk minimarket: nomor kontak, versi, hitungan
MINI = """ALFAMIDI CONTOH
JL. CONTOH RAYA 1 RT. 001/002
KRITIK & SARAN:1500123, CS@CONTOH.CO.ID
WA/SMS : 081100000000
Total Item 1 {item}
SEDEKAH KEMANUSIAAN BAZNAS 173
Total Belanja {total}
Tunai 100,000
Kembalian {kembali}
Tgl. 10-12-2026 07:24:40 V.2026.7.1
NPWP : 01.234.567.8-901.000"""


def test_contact_numbers_never_amount():
    # total tidak terbaca sama sekali -> jangan ambil nomor layanan konsumen / NPWP
    r = parse_receipt(MINI.format(item="", total="", kembali=""))
    assert r.amount not in (1500123, 1234567, 81100000000)
    r = parse_receipt(MINI.format(item="26,827", total="27,000", kembali="73,000"))
    assert r.amount == 27000


def test_version_string_is_not_date(monkeypatch):
    import bot.receipt_parser as rp
    monkeypatch.setattr(rp, "today", lambda: date(2026, 12, 10))
    assert rp.find_date("Tgl. 10-12-2026 07:24:40 V.2026.7.1") == date(2026, 12, 10)
    assert rp.find_date("V.2026.7.1") is None


def test_logic_votes_fix_misread_digit():
    """'27,000' terbaca '21,000' di sebagian besar varian: hitungan (total >= Total Item) memilih yang benar."""
    good = MINI.format(item="26,827", total="27,000", kembali="")
    bad = MINI.format(item="26,827", total="21,000", kembali="")
    res = OCRResult(text=bad, confidence=63, image_hash="h", method="x",
                    variants=[(bad, 63, "a"), (bad, 43, "b"), (good, 47, "c"), (bad, 46, "d"), (good, 56, "e")])
    r = parse_ocr(res)
    assert r.amount == 27000
    assert any("sedekah" in n.lower() and "173" in n for n in r.notes)


def test_deskew_tilted_photo():
    """Foto miring di atas latar bertekstur: baris teks diluruskan (sudut ditemukan lewat profil proyeksi)."""
    import cv2
    import numpy as np

    from bot import ocr
    rng = np.random.default_rng(1)
    img = (rng.integers(150, 230, (900, 700))).astype(np.uint8)          # latar karpet
    cv2.rectangle(img, (150, 80), (550, 820), 250, -1)                    # kertas
    for i, y in enumerate(range(130, 800, 40)):
        cv2.putText(img, f"BARIS {i:02d}  12,345", (170, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, 20, 2)
    M = cv2.getRotationMatrix2D((350, 450), 6, 1.0)
    tilted = cv2.warpAffine(img, M, (700, 900), borderMode=cv2.BORDER_REPLICATE)
    fixed = ocr._deskew(tilted)
    assert fixed.shape != tilted.shape                                   # diputar (kanvas diperluas)
    bw = cv2.adaptiveThreshold(fixed, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)
    s = 800 / max(bw.shape)
    bw = cv2.resize(bw, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else bw
    assert ocr._skew_score(bw, 0) >= max(ocr._skew_score(bw, a) for a in (-3, -1.5, 1.5, 3))


def test_far_date_warning_and_open_by_number(app_env, monkeypatch):
    """Tanggal struk terbaca setahun lalu: kartu memberi peringatan, setelah simpan diberi tahu bulannya,
    dan transaksi bisa dibuka lewat '#ID' / '/tx ID'."""
    from datetime import timedelta

    from telegram import Update

    from bot import handlers as h
    from bot.main import build_app
    from bot.utils import today
    d = app_env
    old = today() - timedelta(days=365)
    text = MINI.format(item="26,827", total="27,000", kembali="73,000").replace(
        "Tgl. 10-12-2026", f"Tgl. {old:%d-%m-%Y}")
    monkeypatch.setattr(h, "extract_text", lambda data, fname="", mime="": OCRResult(
        text=text, confidence=80, image_hash="far1", method="t"))

    async def run():
        app = build_app(request=(sim.FakeRequest(), sim.FakeRequest()))
        await app.initialize()
        send = lambda u: app.process_update(Update.de_json(u, app.bot))  # noqa: E731
        await send(sim.upd(text="/start"))
        await send(sim.upd(photo=SAMPLES / "struk_indomaret.jpg"))
        assert "jauh dari hari ini" in _texts()[-1]
        await send(sim.upd(cb=_cb("ps:")))
        assert "tidak tampil di daftar" in _texts()[-1]
        tx_id = d.q1("SELECT id FROM transactions")["id"]
        await send(sim.upd(text=f"#{tx_id}"))
        assert f"#{tx_id}" in _texts()[-1] and "27.000" in _texts()[-1]
        await send(sim.upd(text=f"/tx {tx_id} 999"))
        assert "#999 tidak ditemukan" in _texts()[-1]
        await app.shutdown()

    asyncio.run(run())
    assert d.q1("SELECT COUNT(*) n FROM transactions")["n"] == 1


def test_merchant_fuzzy_and_corporate():
    from bot.receipt_parser import _clean_lines, find_merchant
    for text, want in [("ALFANIDI CONTOH RAYA\nJL. CONTOH 1", "Alfamidi"), ("STARBUKS COFFEE\nPlaza", "Starbucks"),
                       ("xx\nTotal 10,000\nPT MIDI UTAMA INDONESIA TBK", "Alfamidi"),
                       ("Selamat Datang\nWARUNG BU SRI\nJl x", "Warung Bu Sri"), ("Ca Ga\nTotal 37,000", "")]:
        assert find_merchant(_clean_lines(text), text) == want, text


def test_merchant_learned_from_correction(app_env, monkeypatch):
    """Nama toko dikoreksi sekali -> struk berikutnya dari toko yang sama otomatis memakai nama itu."""
    from telegram import Update

    from bot import handlers as h
    from bot.main import build_app
    d = app_env
    head = "KDAI KOPI PAK UJANG\nJL. MERPATI NO 7 RT 01\n"
    t1 = head + "Total 25,000\nTunai 50,000\nKembali 25,000"
    t2 = "KDAI KOPI PAK UJANC\nJL. MERPATI NO 7 RT 01\nTotal 18,000"        # OCR sedikit beda
    texts = iter([t1, t2])
    monkeypatch.setattr(h, "extract_text", lambda data, fname="", mime="": OCRResult(
        text=next(texts), confidence=80, image_hash=f"h{id(object())}", method="t"))

    async def run():
        app = build_app(request=(sim.FakeRequest(), sim.FakeRequest()))
        await app.initialize()
        send = lambda u: app.process_update(Update.de_json(u, app.bot))  # noqa: E731
        await send(sim.upd(text="/start"))
        await send(sim.upd(photo=SAMPLES / "struk_indomaret.jpg"))
        tx_card_text = _texts()[-1]
        assert "Kdai Kopi Pak Ujang" in tx_card_text
        # koreksi catatan di kartu konfirmasi -> simpan
        await send(sim.upd(cb=next(b["callback_data"] for b in _buttons() if b["callback_data"].endswith(":note"))))
        await send(sim.upd(text="Kedai Kopi Pak Ujang"))
        await send(sim.upd(cb=_cb("ps:")))
        await send(sim.upd(photo=SAMPLES / "struk_indomaret.jpg"))
        assert "Kedai Kopi Pak Ujang" in _texts()[-1]
        await app.shutdown()

    asyncio.run(run())
    assert [r["note"] for r in d.q("SELECT note FROM transactions")] == ["Kedai Kopi Pak Ujang"]

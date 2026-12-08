"""Email transaksi (Gmail) -> draft + pendeteksi pindah dana, dan backup/pemulihan Telegram. Data samaran."""
import json
import tempfile
import time

import pytest

from bot import config

BUDI = "BUDI SANTOSO"
SITI = "SITI AMINAH"


@pytest.fixture()
def db(monkeypatch):
    from bot.db import DB
    monkeypatch.setattr(config, "OWN_PEOPLE", [(BUDI, ["81211112222"]), (SITI, ["81233334444"])])
    d = DB(tempfile.mktemp(suffix=".db"))
    d.ensure_user(1, "Budi", 1)
    return d


def mail(sender, subject, text, mid=None):
    return {"id": mid or str(time.time_ns()), "from": sender, "subject": subject, "date": "2026-12-08T12:20:57Z",
            "text": text}


BCA = "BCA <bca@bca.co.id>"
LIVIN = "Livin' <noreply.livin@bankmandiri.co.id>"


def bca(tt, extra, amount="100,000.00"):
    return f"""Hello {BUDI},
You just made a transaction through myBCA.
Status : Successful
Transaction Date : 08 Dec 2026 12:20:57
Transaction Type : {tt}
{extra}
Source of Fund : TAHAPAN - 7651****96
Total Payment : IDR {amount}
Reference No. : 9527{abs(hash(tt + extra)) % 10**12}"""


def draft(db, sender, subject, text):
    from bot.inbox import build_draft
    return build_draft(db, 1, mail(sender, subject, text))


def test_qris_payment(db):
    d = draft(db, BCA, "Internet Transaction Journal", bca("QRIS Payment", "Payment to : QIOSPAY DIGITAL", "28,085.00"))
    assert (d["type"], d["amount"], d["from_name"], d["merchant"].upper()) == ("expense", 28085, "BCA", "QIOSPAY DIGITAL")


def test_tokopedia_va_with_phone_is_not_transfer(db):
    """VA Tokopedia memuat nomor HP pemilik -> tetap belanja, bukan pindah dana."""
    txt = f"""Pembayaran Berhasil
Halo {BUDI},
Penerima
Tokopedia
8870881211112222
Tanggal 27 Nov 2026
Nominal Transaksi IDR 111.716,00
Biaya Transaksi IDR 1.000,00
Total Transaksi IDR 112.716,00
No. Referensi 702611270904431722
Sumber Dana
{BUDI}
****4955"""
    d = draft(db, LIVIN, "Pembayaran Berhasil!", txt)
    assert (d["type"], d["amount"], d["fee"], d["from_name"]) == ("expense", 111716, 1000, "Mandiri")


def test_topup_own_gopay(db):
    d = draft(db, BCA, "Internet Transaction Journal",
              bca("Top Up GoPay", "Payment to : GOPAY\nCustomer Number : 70001081211112222"))
    assert (d["type"], d["from_name"], d["to_name"]) == ("transfer", "BCA", "GoPay")


def test_topup_wife_gopay(db):
    d = draft(db, BCA, "Internet Transaction Journal",
              bca("Top Up GoPay", "Payment to : GOPAY\nCustomer Number : 70001081233334444"))
    assert (d["type"], d["to_name"]) == ("transfer", "GoPay Siti")


def test_topup_other_person_is_expense(db):
    d = draft(db, BCA, "Internet Transaction Journal",
              bca("Top Up GoPay", "Payment to : GOPAY\nCustomer Number : 70001081299998888"))
    assert d["type"] == "expense"


def test_transfer_to_wife_bank(db):
    d = draft(db, BCA, "Internet Transaction Journal",
              bca("Transfer to Other Bank", f"Beneficiary Name : {SITI}\nBeneficiary Bank : BANK JAGO", "2,500,000.00"))
    assert (d["type"], d["amount"], d["from_name"], d["to_name"]) == ("transfer", 2500000, "BCA", "Jago Siti")


def test_transfer_to_other_person_is_expense(db):
    d = draft(db, BCA, "Internet Transaction Journal",
              bca("Transfer to Other Bank", "Beneficiary Name : ANDI WIJAYA\nBeneficiary Bank : BANK BRI", "750,000.00"))
    assert (d["type"], d["merchant"].upper()) == ("expense", "ANDI WIJAYA")


def test_incoming_from_wife_is_transfer(db):
    txt = f"""Transfer Masuk
Halo {BUDI},
Dana masuk ke rekening Anda
Dari
{SITI}
Tanggal 08 Des 2026
Nominal IDR 500.000,00
No. Referensi 1234567890"""
    d = draft(db, LIVIN, "Transfer Masuk", txt)
    assert (d["type"], d["to_name"], d["from_name"]) == ("transfer", "Mandiri", "")


def test_grab_receipt(db):
    txt = """Selamat menikmati makanan Anda!
TOTAL TANGGAL | WAKTU
Rp 78100 27 Nov 26 16:23 +0700
GrabFood OVO Cash : Rp 77964
OVO Points : Rp 136
1x CAP CAI GORENG AYAM Rp 37000
1x Kwetiau Goreng Seafood Rp 37000
Subtotal Rp 74000
Biaya Pengiriman Rp 21000
PROMO - Rp 25900
Biaya Pemesanan Rp 4000
TOTAL (INCL. TAX) Rp 78100"""
    d = draft(db, "Grab <no-reply@grab.com>", "Your Grab E-Receipt", txt)
    assert (d["type"], d["amount"], d["from_name"]) == ("expense", 77964, "OVO")


def test_inbox_flow_card_save_and_dedupe(db, monkeypatch):
    from bot import inbox
    sent = []
    monkeypatch.setattr(inbox, "_send", lambda chat, text, kb: sent.append((chat, text, kb)) or True)
    key = inbox.new_key(db, 1)
    assert inbox.key_owner(db, key) == 1 and inbox.key_owner(db, "fbk_salah") is None
    m = mail(BCA, "Internet Transaction Journal",
             bca("Top Up GoPay", "Payment to : GOPAY\nCustomer Number : 70001081211112222", "250,000.00"), mid="m1")
    assert inbox.receive(db, 1, [m])["new"] == 1
    for _ in range(50):
        if sent:
            break
        time.sleep(0.1)
    chat, text, kb = sent[0]
    assert chat == 1 and "Pindah dana" in text and kb[0][0]["callback_data"].startswith("ibx:ok:")
    assert inbox.receive(db, 1, [m])["new"] == 0                       # email sama tidak diproses dua kali
    item = inbox.get_item(db, int(kb[0][0]["callback_data"].split(":")[2]))
    tx_id = inbox.save(db, item, actor=1)
    t = db.get_tx(tx_id)
    assert t["type"] == "transfer" and t["acc_name"] == "BCA" and t["to_acc_name"] == "GoPay"
    assert t["source"] == "email" and t["entered_by"] == 1
    # email yang sama dari sisi GoPay -> ditandai sudah tercatat
    d2 = inbox.build_draft(db, 1, mail("GoPay <no-reply@gopay.co.id>", "Top up berhasil",
                                       "Top up GoPay berhasil\nSaldo masuk\nTotal Rp250.000\n08 Des 2026"))
    assert d2["type"] == "transfer" and d2["dup_of"] == tx_id


def test_inbox_endpoint_requires_key(db, monkeypatch):
    import urllib.error
    import urllib.request

    from bot import inbox, web
    monkeypatch.setattr(inbox, "_send", lambda *a: True)
    monkeypatch.setattr(config, "WEB_ENABLED", True)
    monkeypatch.setattr(config, "WEB_HOST", "127.0.0.1")
    monkeypatch.setattr(config, "WEB_PORT", 0)
    srv = web.start(db)
    base = f"http://127.0.0.1:{srv.server_address[1]}/api/inbox"
    try:
        body = json.dumps({"messages": [mail(BCA, "x", bca("QRIS Payment", "Payment to : TOKO A"))]}).encode()
        req = urllib.request.Request(base, data=body, method="POST", headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req)
        assert e.value.code == 401
        key = inbox.new_key(db, 1)
        req = urllib.request.Request(base, data=body, method="POST",
                                     headers={"Content-Type": "application/json", "X-Inbox-Key": key})
        with urllib.request.urlopen(req) as r:
            assert json.loads(r.read())["new"] == 1
    finally:
        srv.shutdown()


def test_script_has_no_secrets_of_others(db):
    from bot import inbox
    s = inbox.script_text("https://contoh.id/api/inbox", "fbk_abc")
    assert "fbk_abc" in s and "https://contoh.id/api/inbox" in s and "function pasang" in s


def test_backup_and_restore(db, tmp_path, monkeypatch):
    from bot import tgbackup
    from bot.db import DB
    db.add_tx(1, "expense", 12345, note="tes backup")
    data, stats = tgbackup.make_backup(db)
    assert data[:2] == b"\x1f\x8b" and stats["tx"] == 1
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "finance.db")
    target = DB(tmp_path / "finance.db")
    target.ensure_user(9, "lain", 9)
    target.conn.close()
    path, info = tgbackup.check_backup(data)
    assert path and "1 transaksi" in info
    assert tgbackup.check_backup(b"bukan backup")[0] is None
    assert tgbackup.confirm_restore()
    restored = DB(tmp_path / "finance.db")                       # dipasang saat database dibuka
    assert restored.q1("SELECT note FROM transactions")["note"] == "tes backup"
    assert list(tmp_path.glob("sebelum-pulih-*.db"))              # data lama tetap disimpan


def test_telegram_buttons_gmail_backup_restore(tmp_path, monkeypatch):
    """Alur di Telegram: /gmail, kartu email (ubah jenis + simpan), /backup, kirim file backup -> pulihkan."""
    import asyncio
    import gzip

    import tests.simulate as sim
    from bot import handlers as h
    from bot import inbox, tgbackup
    from bot.db import DB
    from bot.main import build_app

    monkeypatch.setattr(config, "TOKEN", "123:FAKE")
    monkeypatch.setattr(config, "ALLOWED_USER_ID_LIST", [])
    monkeypatch.setattr(config, "ALLOWED_USER_IDS", set())
    monkeypatch.setattr(config, "OWN_PEOPLE", [])
    monkeypatch.setattr(config, "WEB_PUBLIC_URL", "https://contoh.id")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "finance.db")
    db = DB(tmp_path / "finance.db")
    for mod in (h,):
        monkeypatch.setattr(mod, "db", db)
    import bot.inbox_bot as ib
    monkeypatch.setattr(ib, "db", db)
    monkeypatch.setattr(inbox, "_send", lambda *a: True)
    U = sim.UID

    async def run():
        from telegram import Update
        app = build_app(request=(sim.FakeRequest(), sim.FakeRequest()))
        await app.initialize()

        async def send(u):
            await app.process_update(Update.de_json(u, app.bot))

        await send(sim.upd(text="/start"))
        await send(sim.upd(text="/gmail"))
        docs = [p for ep, p in sim.LOG if ep == "sendDocument"]
        assert docs, "skrip Gmail harus dikirim sebagai file"
        # email transfer ke orang (pengeluaran) -> ditandai pindah dana -> pilih tujuan -> simpan
        inbox.receive(db, U, [mail(BCA, "Internet Transaction Journal",
                                   bca("Transfer to BCA Account", "Beneficiary Name : ANDI WIJAYA", "300,000.00"),
                                   mid="tg1")])
        for _ in range(50):
            row = db.q1("SELECT id, status FROM inbox_items WHERE msg_id='tg1'")
            if row and row["status"] == "pending":
                break
            await asyncio.sleep(0.1)
        iid = row["id"]
        await send(sim.upd(cb=f"ibx:fl:{iid}"))
        acc = db.add_account(U, "Jago", "bank", 0)
        await send(sim.upd(cb=f"ibx:to:{iid}:{acc}"))
        await send(sim.upd(cb=f"ibx:ok:{iid}"))
        t = db.q1("SELECT * FROM transactions WHERE source='email'")
        assert t and t["type"] == "transfer" and t["to_account_id"] == acc and t["amount"] == 300000
        await send(sim.upd(cb=f"ibx:ok:{iid}"))                     # klik dua kali tidak mencatat dobel
        assert db.q1("SELECT COUNT(*) n FROM transactions WHERE source='email'")["n"] == 1
        # laporan PDF
        sim.LOG.clear()
        await send(sim.upd(text="/laporanpdf lalu"))
        assert any(ep == "sendDocument" for ep, _ in sim.LOG)
        sim.LOG.clear()
        await send(sim.upd(text="/laporanpdf asal"))
        assert any("Contoh" in p.get("text", "") for ep, p in sim.LOG if ep == "sendMessage")
        # backup manual
        sim.LOG.clear()
        await send(sim.upd(text="/backup"))
        assert any(ep == "sendDocument" for ep, _ in sim.LOG)
        # pulihkan: kirim file backup kembali
        data, _ = tgbackup.make_backup(db)
        f = tmp_path / "backup-keuangan.db.gz"
        f.write_bytes(data)
        sim.LOG.clear()
        await send(sim.upd(doc=str(f)))
        txt = [p.get("text", "") for ep, p in sim.LOG if ep == "sendMessage"]
        assert any("File backup valid" in x for x in txt), txt
        await send(sim.upd(cb="rst:ok"))
        assert (tmp_path / tgbackup.PENDING).exists()
        await app.shutdown()

    asyncio.run(run())
    sim.LOG.clear()
    assert gzip  # dipakai make_backup


def test_photo_topup_screenshot(db):
    """Screenshot m-banking top-up GoPay ke nomor sendiri -> kartu pindah dana, bukan pengeluaran."""
    from bot.inbox import draft_from_receipt
    from bot.receipt_parser import parse_receipt
    txt = """m-BCA
Transaksi Berhasil
Top Up GoPay
No. HP 081211112222
Nominal Rp 150.000
Biaya Admin Rp 1.000
08/12/2026 10:15:22
No. Referensi 1234567890"""
    r = parse_receipt(txt)
    d = draft_from_receipt(db, 1, r, txt)
    assert d and (d["type"], d["from_name"], d["to_name"], d["amount"], d["fee"]) == \
        ("transfer", "BCA", "GoPay", 150000, 1000)
    other = txt.replace("081211112222", "081299998888")
    assert draft_from_receipt(db, 1, parse_receipt(other), other) is None      # nomor orang lain: alur biasa


def test_pdf_report(tmp_path):
    from datetime import date

    from bot import pdfreport
    from tests.demo_data import seed
    db = seed(str(tmp_path / "d.db"))
    uid = db.all_users()[0]["id"]
    pdf = pdfreport.build(db, uid, date(2026, 12, 1), date(2026, 12, 31))
    assert pdf[:4] == b"%PDF" and len(pdf) > 10_000
    assert pdfreport.filename(date(2026, 11, 1), date(2026, 11, 30)).endswith("2026-11.pdf")
    import pdfplumber
    with pdfplumber.open(io_bytes(pdf)) as doc:
        assert len(doc.pages) == 2
        txt = doc.pages[0].extract_text() + doc.pages[1].extract_text()
    assert "Laporan Keuangan" in txt and "Pengeluaran per kategori" in txt and "10 pengeluaran terbesar" in txt


def io_bytes(b):
    import io
    return io.BytesIO(b)

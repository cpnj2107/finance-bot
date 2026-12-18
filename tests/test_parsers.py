"""Unit test parser (jalankan: python -m pytest -q)."""
import os
import tempfile
from datetime import date, timedelta
import pytest  # noqa: E402

os.environ.setdefault("DB_PATH", tempfile.mktemp(suffix=".db"))
os.environ.setdefault("RECEIPT_DIR", tempfile.mkdtemp())

from bot.db import DB  # noqa: E402
from bot.receipt_parser import parse_receipt  # noqa: E402
from bot.text_parser import parse_message  # noqa: E402
from bot.utils import parse_amount, parse_number, today  # noqa: E402


def test_numbers():
    assert parse_number("1.500.000") == 1500000
    assert parse_number("25.000,50") == 25000.5
    assert parse_number("1,250,000.00") == 1250000
    assert parse_number("1,5") == 1.5
    assert parse_amount("makan 25rb")[0] == 25000
    assert parse_amount("gaji 7,5jt")[0] == 7500000
    assert parse_amount("beli 2 porsi bakso 30k")[0] == 30000
    assert parse_amount("Rp 350.000")[0] == 350000


def _db():
    db = DB(tempfile.mktemp(suffix=".db"))
    db.ensure_user(1, "T", 1)
    db.add_account(1, "BCA", "bank")
    db.add_account(1, "GoPay", "ewallet")
    return db


def test_manual_text():
    db = _db()
    p = parse_message(db, 1, "kopi 18rb @gopay kemarin")[0]
    assert (p.type, p.amount, p.account_name, p.category_name) == ("expense", 18000, "GoPay", "Makan & Minum")
    assert p.date == today() - timedelta(days=1)
    p = parse_message(db, 1, "+5jt gaji @bca")[0]
    assert (p.type, p.category_name) == ("income", "Gaji")
    p = parse_message(db, 1, "tf 1jt bca ke gopay")[0]
    assert (p.type, p.account_name, p.to_account_name) == ("transfer", "BCA", "GoPay")
    assert len(parse_message(db, 1, "bensin 50rb\nparkir 5rb\ntoken listrik 100rb")) == 3


def test_alfamart_cash_bigger_than_total():
    t = today().strftime("%d-%m-%Y")
    text = f"""ALFAMART
    JL. MARGONDA RAYA NO 10 DEPOK
    {t} 18:22 KSR-1
    BERAS 5KG            72.500
    MINYAK GORENG 2L     38.900
    TOTAL BELANJA       111.400
    TUNAI               150.000
    KEMBALI              38.600"""
    r = parse_receipt(text)
    assert r.amount == 111400
    assert r.merchant == "Alfamart"
    assert r.date == today()


def test_livin_mandiri():
    d = today() - timedelta(days=2)
    text = f"""livin' by mandiri
    Transfer Berhasil!
    {d.day} {['', 'Jan','Feb','Mar','Apr','Mei','Jun','Jul','Agu','Sep','Okt','Nov','Des'][d.month]} {d.year}, 08:15 WIB
    Penerima
    ANDI WIJAYA
    BRI - 0123 4567 8901 234
    Nominal Transfer
    Rp 2.000.000,00
    Biaya Transfer Rp 2.500
    Total Transaksi Rp 2.002.500
    No. Referensi 239847120019"""
    r = parse_receipt(text)
    assert r.doc_type == "transfer"
    assert r.amount in (2000000, 2002500)
    assert r.recipient == "Andi Wijaya"
    assert r.bank == "Mandiri"
    assert r.fee == 2500
    assert r.date == d


def test_brimo_and_gopay():
    r = parse_receipt("BRImo\nTransaksi Berhasil\nNominal Rp150.000\nPenerima: TOKO MAJU JAYA\nCatatan: bayar semen")
    assert r.amount == 150000 and r.bank == "BRI" and r.memo == "bayar semen"
    r = parse_receipt("gopay\nKamu menerima uang\nRp75.000\nDari: SARI\n2 Des 2026")
    assert r.direction == "income" and r.amount == 75000 and r.sender == "Sari"


def test_english_invoice():
    r = parse_receipt("INVOICE #INV-4471\nDate: Dec 01, 2026\nBill To: Jockie\nService 1,250,000.00\n"
                      "Tax 137,500.00\nAmount Due IDR 1,387,500.00")
    assert r.doc_type == "invoice" and r.amount == 1387500 and r.ref_no == "INV-4471"


def test_no_phone_numbers_as_amount():
    r = parse_receipt("WARUNG BU SRI\nTelp 081234567890\nNasi rames 15.000\nEs teh 5.000\nTotal 20.000")
    assert r.amount == 20000


GOFOOD = """Thursday, 3 December 2026
Transaction ID: F-1234567890
Hi Pelanggan,
Thanks for using GoFood
Total paid Rp66.500
Transaction details
2 [GM] Ricebox Sei Campur Reguler @Rp50.900 Rp101.800
Total Price Rp101.800
Handling and delivery fee Rp13.500
Other fee(s) Rp3.500
Harga Khusus discount -Rp41.800
Other discounts -Rp10.500
Total payment Rp66.500
Paid with {pay} Rp66.500
Distance 2.9 km Dan Ayam), GDC Depok
Jawa Barat 16412, Indonesia
Pasaraya Blok M GD B, 7th Floor, Kebayoran
Baru, DKI Jakarta Indonesia 12160
Handling and delivery fee Rp13.500
Discount on handling and delivery fee -Rp10.500
Total handling and delivery fee Rp3.000
"""


def test_gofood_total_after_discount():
    """Bukan 'Total Price' (sebelum diskon) & bukan biaya antar: yang dibayar Rp66.500."""
    from datetime import date

    from bot.receipt_parser import parse_receipt
    r = parse_receipt(GOFOOD.format(pay="Cash"))
    assert r.amount == 66500
    assert r.date == date(2026, 12, 3)
    assert r.merchant == "GoFood"
    assert r.pay_method == "cash"
    assert r.items == [("Ricebox Sei Campur Reguler ×2", 101800.0)]       # alamat/kode pos bukan item
    r = parse_receipt(GOFOOD.format(pay="GoPay"))
    assert r.amount == 66500 and r.pay_method == "noncash" and r.bank == "GoPay"


def test_supermarket_discount_keeps_total():
    from bot.receipt_parser import parse_receipt
    txt = """INDOMARET
JL. MARGONDA RAYA 10 DEPOK
SUSU UHT 1L 2 x 18.500 37.000
ROTI TAWAR 15.000
HARGA JUAL : 52.000
DISKON : 5.000
TOTAL : 47.000
TUNAI : 50.000
KEMBALI : 3.000"""
    r = parse_receipt(txt)
    assert r.amount == 47000 and r.pay_method == "cash"


def test_bulk_list_from_notes():
    """Daftar disalin dari aplikasi Catatan: tanda centang, judul bagian, tanggal tanpa tahun."""
    import os
    import tempfile
    from datetime import date

    from bot.db import DB
    from bot.text_parser import parse_message
    db = DB(tempfile.mktemp(suffix=".db"))
    db.ensure_user(1, "x", 1)
    txt = """Pengeluaran :
- [x] Tgl 1 februari bayar 1 vas bunga anggrek ultah kantor 01 3.002.500 ke mba sari
✅ Tgl 27 januari uang buka duka pak budi 1.102.500 ke sari
2. Tgl 13 januari setoran ke toko 1 (andi) 5.002.500
Pemasukan :
• tgl 5 januari pembayaran proyek 20.000.000
27 jan 2025 kado 150rb"""
    ps = parse_message(db, 1, txt)
    got = [(p.type, p.amount, p.date.month, p.date.day) for p in ps]
    assert got == [("expense", 3002500, 2, 1), ("expense", 1102500, 1, 27), ("expense", 5002500, 1, 13),
                   ("income", 20000000, 1, 5), ("income", 150000, 1, 27)]
    assert ps[0].category_name == "Sosial & Donasi" and ps[1].category_name == "Sosial & Donasi"
    assert ps[-1].date == date(2025, 1, 27)                 # tahun tidak terbaca sebagai nominal
    assert not ps[0].note.startswith("[") and "Tgl" not in ps[0].note
    os.environ.pop("X", None)


GRAB = """Your Grab E-Receipt
Selamat menikmati makanan Anda!
TOTAL TANGGAL | WAKTU
Rp 78100 27 Nov 26 16:23 +0700
Jenis Kendaraan: Detail Pembayaran:
GrabFood OVO Cash : Rp 77964
Diterbitkan oleh Pengemudi OVO Points : Rp 136
Pesanan ID 1x CAP CAI GORENG AYAM Rp 37000
A-XXXX 1x Kwetiau Goreng Seafood Rp 37000
Bakmi Contoh - Rempoa Subtotal Rp 74000
Jl. Contoh No 1, Ciputat, 15412 Biaya Pengiriman Rp 21000
Pengantaran Premium Rp 5000
HEMATPROMO - Rp 25900
Lokasi Pengantaran: Biaya Pemesanan Rp 4000
TOTAL (INCL. TAX) Rp 78100"""

MANDIRI = """Pembayaran Berhasil!
Livin' <noreply.livin@bankmandiri.co.id>
Halo PELANGGAN,
Penerima
Tokopedia
8870880000012345
Tanggal 27 Nov 2026
Jam 09:04:43 WIB
Nominal Transaksi IDR 111.716,00
Biaya Transaksi IDR 1.000,00
Total Transaksi IDR 112.716,00
No. Referensi 702611270904431722
Sumber Dana
PELANGGAN
****4955"""

BCA_QRIS = """Internet Transaction Journal
Hello PELANGGAN,
You just made a transaction through myBCA.
Status : Successful
Transaction Date : 08 Dec 2026 12:20:57
Transaction Type : QRIS Payment
Payment to : QIOSPAY DIGITAL
Source of Fund : TAHAPAN - 7651****96
Total Payment : IDR 28,085.00
Reference No. : 9527120261208122054223QRS1654820080"""


def test_email_receipts():
    from datetime import date

    from bot.receipt_parser import parse_receipt
    g = parse_receipt(GRAB)
    assert g.amount == 77964 and g.bank == "OVO" and g.merchant == "GrabFood"      # 136 dibayar poin OVO
    assert g.date == date(2026, 11, 27)
    m = parse_receipt(MANDIRI)
    assert (m.amount, m.fee, m.bank, m.merchant) == (111716, 1000, "Mandiri", "Tokopedia")
    b = parse_receipt(BCA_QRIS)
    assert (b.amount, b.bank, b.date) == (28085, "BCA", date(2026, 12, 8))


def test_merchant_carrisatsbn_makan(tmp_path):
    """Merchant QRIS CARRISATSBN dikenali sebagai Makan & Minum (juga untuk database lama lewat sinkron)."""
    from bot.categorizer import categorize
    from bot.db import DB
    db = DB(tmp_path / "f.db")
    db.ensure_user(1, "A", 1)
    for text in ("Pembayaran QRIS CARRISATSBN", "carrisatsbn 35rb", "Carrisa TSBN"):
        cat, conf, kw = categorize(db, 1, text, "expense")
        assert cat["name"] == "Makan & Minum", text
    # database lama: kata kunci baru ditambahkan saat bot dinyalakan ulang
    db.conn.execute("UPDATE categories SET keywords='makan' WHERE name='Makan & Minum'")
    db.conn.execute("DROP TABLE default_kw_offered")   # database versi lama belum punya tabel ini
    db.conn.commit()
    db2 = DB(tmp_path / "f.db")
    assert categorize(db2, 1, "QRIS CARRISATSBN", "expense")[0]["name"] == "Makan & Minum"


def test_income_with_affixes(tmp_path):
    """'mendapatkan uang 500k' = pemasukan (dulu terbaca pengeluaran)."""
    from bot.db import DB
    from bot.text_parser import parse_message
    db = DB(tmp_path / "f.db")
    db.ensure_user(1, "A", 1)
    for text, typ in [("mendapatkan uang 500k", "income"), ("dapat uang 500k", "income"),
                      ("menerima pembayaran 2jt", "income"), ("dikasih ibu 500rb", "income"),
                      ("ditransfer klien 3jt", "income"), ("gajian 7jt", "income"), ("motor terjual 8jt", "income"),
                      ("beli sepatu dapat diskon 50rb", "expense"), ("kirim ke ibu 500rb", "expense"),
                      ("bayar hutang dari gaji 500rb", "expense"), ("makan siang 25rb", "expense")]:
        p = parse_message(db, 1, text)[0]
        assert p.type == typ, text
    p = parse_message(db, 1, "mendapatkan uang 500k")[0]
    assert p.amount == 500000


@pytest.mark.parametrize("text,want", [
    ("m-BCA\nMutasi Rekening\n09/12 TRSF E-BANKING CR\n0912/FTSCY/WS95031\n500.000,00 CR\nBUDI SANTOSO", "income"),
    ("m-BCA\nMutasi Rekening\n09/12 TRSF E-BANKING DB\n0912/FTFVA/WS95031\n150.000,00 DB\nPLN PREPAID", "expense"),
    ("KlikBCA\nKredit Rp 1.250.000,00\nKeterangan: SWITCHING CR TRF DARI BANK MANDIRI\nTanggal 09/12/2026", "income"),
    ("BCA\nBI-FAST CR TRANSFER DR 014 BUDI SANTOSO\nRp 750.000,00\n09/12/2026", "income"),
    ("myBCA\nTransfer Masuk\nRp 500.000,00\nDari BUDI SANTOSO\nBank BCA\n09 Des 2026 10:15:22 WIB", "income"),
    ("m-BCA\nTransfer Berhasil\nKe BUDI SANTOSO\nRp 500.000,00\n09/12/2026", "expense"),
    ("BCA\nPembayaran Kartu Kredit Berhasil\nRp 2.000.000,00\n09/12/2026", "expense"),
])
def test_bca_incoming_vs_outgoing(text, want):
    r = parse_receipt(text)
    assert r.direction == want
    if want == "income":
        assert r.doc_type == "transfer"


def test_bca_mutation_sender():
    r = parse_receipt("m-BCA\nMutasi Rekening\n09/12 TRSF E-BANKING CR\n0912/FTSCY/WS95031\n500.000,00 CR\nBUDI SANTOSO")
    assert r.sender == "Budi Santoso"
    r = parse_receipt("BCA\nBI-FAST CR TRANSFER DR 014 BUDI SANTOSO\nRp 750.000,00\n09/12/2026")
    assert r.sender == "Budi Santoso"


@pytest.mark.parametrize("text,typ,amount,note", [
    ("Belanja daging ayam 54k", "expense", 54000, "Belanja daging ayam"),
    ("Belanja daging ayam 54rb", "expense", 54000, "Belanja daging ayam"),
    ("Pengeluaran parkir 5rb", "expense", 5000, "Pengeluaran parkir"),
    ("Biaya admin 6500", "expense", 6500, "Biaya admin"),
    ("Pemasukan jualan 150rb", "income", 150000, "Pemasukan jualan"),
])
def test_keyword_start_is_transaction_not_header(tmp_path, text, typ, amount, note):
    """Kalimat yang diawali kata judul (Belanja/Pengeluaran/...) tapi punya nominal = transaksi."""
    from bot.db import DB
    from bot.text_parser import parse_message
    db = DB(tmp_path / "f.db")
    db.ensure_user(1, "A", 1)
    out = parse_message(db, 1, text)
    assert len(out) == 1 and out[0].amount == amount and out[0].type == typ and out[0].note == note


def test_section_headers_still_work(tmp_path):
    from bot.db import DB
    from bot.text_parser import parse_message
    db = DB(tmp_path / "f.db")
    db.ensure_user(1, "A", 1)
    out = parse_message(db, 1, "Belanja bulan ini:\n- ayam 20rb\n- sayur 10rb\nPemasukan :\n- jual kue 50rb")
    assert [(p.amount, p.type) for p in out] == [(20000, "expense"), (10000, "expense"), (50000, "income")]


@pytest.mark.parametrize("text,cat", [
    ("service motor 150rb", "Maintenance"), ("servis mobil 1,2jt", "Maintenance"), ("service 200rb", "Maintenance"),
    ("perawatan 100rb", "Maintenance"), ("perbaikan rumah 2jt", "Rumah"), ("renovasi dapur 5jt", "Rumah"),
    ("ganti oli 60rb", "Maintenance"), ("servis ac 150rb", "Maintenance"), ("tukang 300rb", "Rumah"),
    ("servis laptop 350rb", "Maintenance"), ("tambal ban 15rb", "Maintenance"),
    ("bensin 50rb", "Transportasi"), ("sewa rumah 2jt", "Rumah"), ("perawatan wajah 200rb", "Perawatan Diri"),
    ("cat rambut 120rb", "Perawatan Diri"), ("service charge 15rb", "Makan & Minum"),
    # kata umum (servis/perawatan/perbaikan) kalah dari kata kunci spesifik
    ("perawatan gigi 300k", "Kesehatan"), ("servis gigi 100k", "Kesehatan"),
    ("biaya perawatan ibu di rs 2jt", "Kesehatan"), ("gofood 50k service fee", "Makan & Minum"),
    ("grab service fee 3k", "Transportasi"), ("service fee 5k", "Biaya Admin"),
    ("biaya maintenance kartu 10k", "Biaya Admin"),
    # urusan rumah tetap di Rumah
    ("perbaikan atap 500k", "Rumah"), ("perbaikan pagar 300k", "Rumah"), ("perawatan taman 200k", "Rumah"),
    ("servis pompa air 150k", "Rumah"), ("service ac rumah 150k", "Rumah"),
    ("cat rumah dan perbaikan atap 2jt", "Rumah"), ("perawatan rumah sakit 3jt", "Kesehatan"),
    ("cat mobil 1jt", "Maintenance"), ("cuci motor 15rb", "Maintenance"), ("cat kuku 30rb", "Perawatan Diri"),
])
def test_maintenance_category(tmp_path, text, cat):
    from bot.db import DB
    from bot.text_parser import parse_message
    db = DB(tmp_path / "f.db")
    db.ensure_user(1, "A", 1)
    assert parse_message(db, 1, text)[0].category_name == cat


def test_migration_v3_adds_maintenance(tmp_path):
    from bot.categorizer import categorize
    from bot.db import DB
    path = tmp_path / "old.db"
    d = DB(path)
    d.ensure_user(1, "A", 1)
    d.conn.execute("DELETE FROM categories WHERE name='Maintenance'")
    d.conn.execute("UPDATE categories SET keywords='bensin,parkir,service motor,bengkel,oli,ban' WHERE name='Transportasi'")
    d.conn.execute("UPDATE categories SET keywords='sewa,renovasi,tukang,cat,laundry' WHERE name='Rumah'")
    d.conn.execute("PRAGMA user_version=2")
    d.conn.execute("DROP TABLE default_kw_offered")
    d.conn.commit()
    d2 = DB(path)
    assert d2.category_by_name(1, "Maintenance", "expense")
    assert "bengkel" not in d2.category_by_name(1, "Transportasi", "expense")["keywords"].split(",")
    assert "tukang" in d2.category_by_name(1, "Rumah", "expense")["keywords"].split(",")
    assert categorize(d2, 1, "bengkel ganti oli", "expense")[0]["name"] == "Maintenance"
    assert categorize(d2, 1, "bensin", "expense")[0]["name"] == "Transportasi"


def test_deleted_default_keyword_stays_deleted(tmp_path):
    from bot.db import DB
    path = tmp_path / "f.db"
    d = DB(path)
    d.ensure_user(1, "A", 1)
    c = d.category_by_name(1, "Maintenance", "expense")
    kws = [k for k in c["keywords"].split(",") if k not in ("perawatan", "service")]
    d.conn.execute("UPDATE categories SET keywords=? WHERE id=?", (",".join(kws), c["id"]))
    d.conn.commit()
    d2 = DB(path)
    got = d2.category_by_name(1, "Maintenance", "expense")["keywords"].split(",")
    assert "perawatan" not in got and "service" not in got and "ganti oli" in got


def test_migration_v4_restores_rumah(tmp_path):
    from bot.db import DB
    path = tmp_path / "f.db"
    d = DB(path)
    d.ensure_user(1, "A", 1)
    d.conn.execute("UPDATE categories SET keywords=keywords||',perbaikan rumah,perawatan rumah' WHERE name='Rumah'")
    d.conn.execute("PRAGMA user_version=3")
    d.conn.commit()
    got = DB(path).category_by_name(1, "Rumah", "expense")["keywords"].split(",")
    assert "perawatan rumah" not in got and "perbaikan rumah" not in got and "tukang" in got


@pytest.mark.parametrize("text,want", [
    ("Pemasukan 2026:\njual kue 100k", [("income", 100000)]),
    ("Belanja bulanan Desember 2026:\nberas 70k\nminyak 30k", [("expense", 70000), ("expense", 30000)]),
    ("Belanja Desember 2026\nberas 70k", [("expense", 70000)]),
    ("Belanja daging ayam 54k", [("expense", 54000)]),
    ("biaya 2000", [("expense", 2000)]),
])
def test_section_header_with_year(tmp_path, text, want):
    from bot.db import DB
    from bot.text_parser import parse_message
    db = DB(tmp_path / "f.db")
    db.ensure_user(1, "A", 1)
    assert [(p.type, p.amount) for p in parse_message(db, 1, text)] == want


def test_period_compare_week_month_year(tmp_path):
    from datetime import date, timedelta
    from bot.db import DB
    from bot.web import period_compare
    db = DB(tmp_path / "f.db")
    db.ensure_user(1, "A", 1)
    t = date(2026, 12, 18)                      # Jumat
    for i in range(40):
        db.add_tx(1, "expense", 10000, date_=t - timedelta(days=i))
    w = period_compare(db, 1, date(2026, 12, 14), date(2026, 12, 20), t)
    assert w["mode"] == "minggu" and w["upto"] == "Sampai Jumat" and w["cut_label"] == ("18 Des", "11 Des")
    assert w["to_date"]["cur"]["expense"] == 50000 and w["to_date"]["prev"]["expense"] == 50000
    assert w["cur"]["expense"][5:] == [None, None] and w["prev_full"]["expense"] == 70000
    m = period_compare(db, 1, date(2026, 12, 1), date(2026, 12, 31), t)
    assert m["kind"] == "line" and m["prev_label"] == "November" and len(m["labels"]) == 31
    assert m["to_date"]["prev"]["expense"] == 10000 * 10   # 9–18 Nov
    y = period_compare(db, 1, date(2026, 1, 1), date(2026, 12, 31), t)
    assert y["mode"] == "tahun" and y["labels"][0] == "Jan" and y["cur"]["expense"][11] == 180000
    jan = period_compare(db, 1, date(2027, 1, 1), date(2027, 1, 31), t)    # masa depan: kosong
    assert jan["prev_label"] == "Desember 2026" and jan["to_date"]["cur"]["expense"] == 0
    c = period_compare(db, 1, date(2026, 12, 1), date(2026, 12, 18), t, "custom")
    assert c["prev_range"] == "13–30 Nov 2026" and len(c["labels"]) == 18

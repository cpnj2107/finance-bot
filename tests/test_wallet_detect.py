"""Deteksi dompet otomatis dari bukti transaksi."""
import os
import tempfile
from types import SimpleNamespace

os.environ["DB_PATH"] = os.environ.get("DB_PATH") or tempfile.mktemp(suffix=".db")
os.environ.setdefault("RECEIPT_DIR", tempfile.mkdtemp())

from bot import handlers as h  # noqa: E402
from bot.db import DB  # noqa: E402
from bot.receipt_parser import find_bank, parse_receipt  # noqa: E402


def fresh(uid):
    h.db = DB(tempfile.mktemp(suffix=".db"))
    h.db.ensure_user(uid, "T", uid)
    return h.db


def test_find_bank_source_not_destination():
    t = "Transfer Berhasil\nRp 500.000\nSumber Dana\nTahapan BCA 0281234567\nBank Tujuan : BRI\nNama Penerima : ANDI"
    assert find_bank(t) == "BCA"
    assert find_bank("livin' by mandiri\nTransfer Berhasil\nPenerima\nANDI\nBCA - 0123") == "Mandiri"
    assert find_bank("BRImo\nTransaksi Berhasil\nSumber dana BRI\nTujuan BNI") == "BRI"
    assert find_bank("DANA\nKamu menerima uang\nRp150.000") == "DANA"
    assert find_bank("Transfer dana berhasil\nBank Tujuan: BCA") != "DANA"


def test_receipt_payment_method():
    cash = parse_receipt("INDOMARET\nAQUA 5.000\nTOTAL 5.000\nTUNAI 10.000\nKEMBALI 5.000")
    assert cash.pay_method == "cash" and cash.bank == ""
    debit = parse_receipt("SUPERINDO\nBERAS 72.500\nTOTAL 72.500\nDEBIT BCA 72.500")
    assert debit.pay_method == "noncash" and debit.bank == "BCA"
    qris = parse_receipt("KOPI KENANGAN\nKOPI 25.000\nTOTAL 25.000\nQRIS GOPAY 25.000")
    assert qris.pay_method == "noncash" and qris.bank == "GoPay"


def test_choose_account_creates_bank_wallet_instead_of_cash():
    db = fresh(1)
    r = parse_receipt("m-BCA\nTransfer Berhasil\nRp 1.250.000\nNama Penerima : SITI\nJumlah Transfer : Rp 1.250.000")
    acc_id, new, why = h.choose_account(1, r, "")
    assert acc_id is None and new == {"name": "BCA", "kind": "bank"}
    db.add_account(1, "BCA", "bank", 0)
    acc_id, new, _ = h.choose_account(1, r, "")
    assert db.q1("SELECT name FROM accounts WHERE id=?", (acc_id,))["name"] == "BCA" and new is None


def test_choose_account_ewallet_and_cash_receipt():
    db = fresh(2)
    r = parse_receipt("DANA\nKamu menerima uang\nRp150.000\nDari: BUDI")
    _, new, _ = h.choose_account(2, r, "")
    assert new == {"name": "DANA", "kind": "ewallet"}
    cash = parse_receipt("ALFAMART\nROTI 12.000\nTOTAL 12.000\nTUNAI 20.000\nKEMBALI 8.000")
    acc_id, new, _ = h.choose_account(2, cash, "")
    assert db.q1("SELECT kind FROM accounts WHERE id=?", (acc_id,))["kind"] == "cash"


def test_transfer_without_bank_never_goes_to_cash():
    db = fresh(3)
    r = SimpleNamespace(doc_type="transfer", pay_method="noncash", bank="")
    acc_id, new, _ = h.choose_account(3, r, "")
    assert acc_id is None and new["kind"] == "bank"
    bri = db.add_account(3, "BRI", "bank", 0)
    acc_id, _, _ = h.choose_account(3, r, "")
    assert acc_id == bri


def test_remembered_choice_and_caption():
    db = fresh(4)
    usaha = db.add_account(4, "BCA_Usaha", "bank", 0)
    db.add_account(4, "BCA", "bank", 0)
    r = parse_receipt("m-BCA\nTransfer Berhasil\nRp 50.000")
    db.remember_bank_account(4, "BCA", usaha)
    assert h.choose_account(4, r, "")[0] == usaha
    tunai = db.account_by_name(4, "Tunai")["id"]
    assert h.choose_account(4, r, "@tunai")[0] == tunai
    assert db.account_by_name(4, "bca_usaha")["id"] == usaha

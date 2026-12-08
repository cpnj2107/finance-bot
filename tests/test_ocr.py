"""Test OCR end-to-end memakai contoh dokumen di tests/samples (butuh Tesseract terpasang)."""
import os
import shutil
import tempfile
from datetime import date
from pathlib import Path

import pytest

os.environ.setdefault("DB_PATH", tempfile.mktemp(suffix=".db"))
os.environ.setdefault("RECEIPT_DIR", tempfile.mkdtemp())

from bot.ocr import extract_text  # noqa: E402
from bot.receipt_parser import parse_receipt  # noqa: E402

S = Path(__file__).parent / "samples"
pytestmark = pytest.mark.skipif(shutil.which("tesseract") is None or not (S / "struk_indomaret.jpg").exists(),
                                reason="Tesseract belum terpasang / gambar contoh tidak ada")


def run(name):
    data = (S / name).read_bytes()
    return parse_receipt(extract_text(data, name).text)


def test_struk():
    r = run("struk_indomaret.jpg")
    assert (r.amount, r.merchant, r.doc_type) == (90900, "Indomaret", "receipt")


def test_struk_foto_jelek_dikoreksi():
    r = run("struk_jelek.jpg")
    assert r.amount == 90900  # OCR membaca 99.900, dikoreksi lewat tunai-kembalian & jumlah item


def test_transfer():
    r = run("transfer_bca.png")
    assert (r.amount, r.recipient, r.bank, r.doc_type) == (1250000, "Siti Rahayu", "BCA", "transfer")
    assert r.date == date(2026, 12, 7) or r.date is None  # tanggal di luar rentang wajar diabaikan


def test_dana_masuk_dark_mode():
    r = run("dana_masuk.png")
    assert (r.amount, r.direction, r.sender) == (150000, "income", "Budi Santoso")


def test_invoice_pdf():
    r = run("invoice_indihome.pdf")
    assert (r.amount, r.doc_type, r.ref_no) == (416250, "invoice", "INV-2026-11-889123")

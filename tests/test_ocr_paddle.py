"""Uji coba PaddleOCR: susun baris dari kotak, layanan (model palsu), cadangan Tesseract, mode gabungan, uji banding."""
import io
import math
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np
import pytest

from bot import config, ocr, ocrsvc
from bot.receipt_parser import parse_ocr

SAMPLES = Path(__file__).parent / "samples"


def _box(text, x, y, w, h=24, deg=-5.0, score=0.95):
    """Kotak teks miring (deg) dengan sudut kiri-atas di (x, y) — seperti foto struk yang diputar."""
    a = math.radians(deg)
    ux, uy = math.cos(a), math.sin(a)          # arah baris
    vx, vy = -math.sin(a), math.cos(a)         # arah ke bawah
    p0 = (x, y)
    p1 = (x + w * ux, y + w * uy)
    p2 = (p1[0] + h * vx, p1[1] + h * vy)
    p3 = (x + h * vx, y + h * vy)
    return {"text": text, "score": score, "poly": [list(p0), list(p1), list(p2), list(p3)]}


def _receipt_boxes(deg=-5.0):
    """Struk minimarket miring: label di kiri, angka jauh di kanan (pada foto miring, angka tampak lebih tinggi)."""
    a = math.radians(deg)
    rows = [("ALFAMIDI CONTOH", None), ("Total Item 1", "26,827"), ("SEDEKAH KEMANUSIAAN BAZNAS", "173"),
            ("Total Belanja", "27,000"), ("Tunai", "100,000"), ("Kembalian", "73,000"),
            ("Tgl. 10-12-2026 07:24:40", None)]
    items = []
    for i, (label, val) in enumerate(rows):
        y0 = 100 + i * 40
        items.append(_box(label, 50, y0, 14 * len(label), deg=deg))
        if val:
            dx = 520
            items.append(_box(val, 50 + dx * math.cos(a), y0 + dx * math.sin(a), 14 * len(val), deg=deg))
    return items


def test_lines_from_tilted_boxes():
    lines = ocr.lines_from_items(_receipt_boxes(-5.0))
    assert "Total Belanja 27,000" in lines
    assert "Tunai 100,000" in lines and "Kembalian 73,000" in lines
    assert lines[0] == "ALFAMIDI CONTOH" and lines[-1].startswith("Tgl.")
    # arah miring sebaliknya juga
    assert "Total Belanja 27,000" in ocr.lines_from_items(_receipt_boxes(+6.0))


# ------------------------------------------------------------------ layanan dengan model palsu
class FakePaddle:
    """Meniru PaddleOCR.predict(): daftar hasil berisi rec_texts / rec_scores / rec_polys."""

    def __init__(self, items):
        self.items = items

    def predict(self, img):
        assert img.ndim == 3
        return [{"rec_texts": [i["text"] for i in self.items], "rec_scores": [i["score"] for i in self.items],
                 "rec_polys": [np.array(i["poly"]) for i in self.items]}]


@pytest.fixture()
def paddle_server(monkeypatch):
    eng = ocrsvc.Engine()
    eng.model = FakePaddle(_receipt_boxes(-5.0))
    eng.load = lambda: eng.model                       # tanpa unduh model
    monkeypatch.setattr(ocrsvc, "ENGINE", eng)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), ocrsvc.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(ocrsvc, "OCR_URL", f"http://127.0.0.1:{srv.server_address[1]}")
    yield eng
    srv.shutdown()


def _png_bytes():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (800, 1100), "white").save(buf, "PNG")
    return buf.getvalue()


def test_paddle_engine_end_to_end(paddle_server):
    assert ocrsvc.available()
    res = ocr.extract_text(_png_bytes(), "s.png", engine="paddle")
    assert res.method.startswith("paddle:")
    assert "Total Belanja 27,000" in res.text and res.confidence > 90
    r = parse_ocr(res)
    assert r.amount == 27000
    assert str(r.date) == "2026-12-10"


def test_paddle_down_falls_back_to_tesseract(monkeypatch):
    monkeypatch.setattr(ocrsvc, "OCR_URL", "http://127.0.0.1:9")
    data = (SAMPLES / "struk_indomaret.jpg").read_bytes()
    res = ocr.extract_text(data, "s.jpg", engine="paddle")
    assert not res.method.startswith("paddle") and res.text.strip()


def test_gabungan_votes_both(paddle_server):
    data = (SAMPLES / "struk_indomaret.jpg").read_bytes()
    res = ocr.extract_text(data, "s.jpg", engine="gabungan")
    methods = [m for _t, _c, m in res.variants]
    assert methods[:2] == ["paddle", "paddle#2"] and len(methods) >= 3
    assert res.method.startswith("paddle:")


def test_service_rejects_bad_image(paddle_server):
    with pytest.raises(ocrsvc.OcrError):
        ocrsvc.recognize(b"bukan gambar")


def test_config_default_is_tesseract():
    assert config.OCR_ENGINE in ("tesseract", "paddle", "gabungan")


# ------------------------------------------------------------------ uji banding
def test_bench_from_db(tmp_path, monkeypatch, paddle_server, capsys):
    from datetime import date

    from bot import ocr_bench
    from bot.db import DB
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "f.db")
    monkeypatch.setattr(config, "RECEIPT_DIR", tmp_path / "r")
    d = DB(tmp_path / "f.db")
    d.ensure_user(1, "A", 1)
    img = tmp_path / "r" / "1" / "struk.png"
    img.parent.mkdir(parents=True)
    img.write_bytes(_png_bytes())
    cat = d.category_by_name(1, "Belanja Harian")["id"]
    # struk dipecah dua transaksi -> dijumlahkan jadi 27.000
    d.add_tx(1, "expense", 20000, category_id=cat, date_=date(2026, 12, 10), note="Alfamidi", receipt_path=str(img))
    d.add_tx(1, "expense", 7000, category_id=cat, date_=date(2026, 12, 10), note="Alfamidi", receipt_path=str(img))
    cases = ocr_bench.cases_from_db(10)
    assert len(cases) == 1 and cases[0].amount == 27000
    assert ocr_bench.main(["--maks", "5"]) == 0
    out = capsys.readouterr().out
    assert "RINGKASAN" in out and "paddle" in out and "tesseract" in out
    assert "nominal benar 1/1" in out.split("paddle", 1)[1]      # PaddleOCR (palsu) benar


def test_bench_folder_keys_from_filename(tmp_path, monkeypatch, capsys):
    from bot import ocr_bench
    monkeypatch.setattr(ocrsvc, "OCR_URL", "http://127.0.0.1:9")
    (tmp_path / "toko_151190_2026-12-09.jpg").write_bytes((SAMPLES / "struk_indomaret.jpg").read_bytes())
    cases = ocr_bench.cases_from_folder(tmp_path, 10)
    assert cases[0].amount == 151190 and str(cases[0].date) == "2026-12-09"
    assert ocr_bench.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "hanya Tesseract" in out and "RINGKASAN" in out


def test_paddle_unsure_gets_tesseract_help(paddle_server):
    """PaddleOCR tidak menemukan total -> Tesseract ikut membaca (voting); bila yakin -> PaddleOCR saja."""
    paddle_server.model = FakePaddle([_box("TOKO CONTOH", 50, 100, 200, deg=0), _box("terima kasih", 50, 160, 200, deg=0)])
    data = (SAMPLES / "struk_indomaret.jpg").read_bytes()
    res = ocr.extract_text(data, "s.jpg", engine="paddle")
    assert "+tesseract" in res.method and len(res.variants) >= 3
    paddle_server.model = FakePaddle(_receipt_boxes(-5.0))
    res = ocr.extract_text(_png_bytes(), "s.png", engine="paddle")
    assert res.method.startswith("paddle:") and "+tesseract" not in res.method and len(res.variants) == 1


def test_engine_default_tier_medium(monkeypatch):
    monkeypatch.delenv("OCR_PADDLE_MODEL", raising=False)
    assert ocrsvc.Engine().name == "PP-OCRv6_medium"

"""Layanan PaddleOCR tiruan untuk semua tes (model asli tidak diunduh di lingkungan tes).

Contoh di tests/samples/<file> dikenali dari isi file-nya; teks hasil bacanya ada di <file>.ocr.txt dan
dikembalikan sebagai potongan teks per baris (format sama dengan layanan asli). Gambar lain -> tanpa teks.
"""
import hashlib
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

SAMPLES = Path(__file__).parent / "samples"


def _sample_texts() -> dict:
    out = {}
    for txt in SAMPLES.glob("*.ocr.txt"):
        img = SAMPLES / txt.name[: -len(".ocr.txt")]
        if img.exists():
            out[hashlib.sha1(img.read_bytes()).hexdigest()] = txt.read_text()
    return out


class SampleEngine:
    """Meniru ocrsvc.Engine: recognize(bytes) -> {"items": [...], "size": [w, h], ...}."""
    name = "PP-OCRv6_fake"
    model = object()
    lock = threading.Lock()

    def __init__(self):
        self.texts = _sample_texts()

    def load(self):
        return self.model

    def recognize(self, data: bytes) -> dict:
        text = self.texts.get(hashlib.sha1(data).hexdigest(), "")
        items = []
        for i, ln in enumerate(t for t in text.splitlines() if t.strip()):
            y = 40 + i * 36
            w = 14 * len(ln)
            items.append({"text": ln, "score": 0.97, "poly": [[20, y], [20 + w, y], [20 + w, y + 26], [20, y + 26]]})
        return {"items": items, "size": [1000, 1400], "seconds": 0.01, "model": self.name}


@pytest.fixture(autouse=True)
def fake_paddle(monkeypatch):
    from bot import ocrsvc
    eng = SampleEngine()
    monkeypatch.setattr(ocrsvc, "ENGINE", eng)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), ocrsvc.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(ocrsvc, "OCR_URL", f"http://127.0.0.1:{srv.server_address[1]}")
    yield eng
    srv.shutdown()

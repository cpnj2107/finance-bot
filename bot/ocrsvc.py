"""Layanan OCR PaddleOCR (PP-OCRv6) bersama untuk semua bot di VPS.

Berjalan di lingkungan Python TERPISAH (/opt/finance-bot/.venv-ocr) karena PaddleOCR membawa OpenCV versi lain
yang bisa bentrok dengan OpenCV milik bot. Bot berbicara dengannya lewat HTTP lokal (127.0.0.1), sama seperti
layanan suara. Model PP-OCRv6 (format ONNX, dijalankan onnxruntime di CPU) dimuat saat layanan menyala dan tetap
siaga di memori (OCR_IDLE_MIN=0); bila OCR_IDLE_MIN diisi, dilepas setelah sekian menit tidak dipakai.

    Server : /opt/finance-bot/.venv-ocr/bin/python -m bot.ocrsvc     (layanan systemd financebot-ocr)
    Klien  : ocrsvc.recognize(bytes_gambar) -> {"items": [{"text","score","poly"}], "size": [w,h], ...}

Modul ini sengaja hanya memakai pustaka bawaan Python di tingkat atas, supaya bisa diimpor dari kedua
lingkungan Python (bot & layanan).
"""
from __future__ import annotations

import gc
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env():
    """Baca .env bot utama tanpa python-dotenv (lingkungan layanan tidak memasangnya)."""
    path = Path(os.getenv("FINANCEBOT_ENV") or BASE_DIR / ".env")
    try:
        for ln in path.read_text().splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#") and "=" in ln:
                k, v = ln.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except OSError:
        pass


_load_env()
OCR_URL = (os.getenv("OCR_URL", "").strip() or f"http://127.0.0.1:{os.getenv('OCR_PORT', '8097')}").rstrip("/")
MAX_BYTES = 20 * 1024 * 1024
TIERS = ("tiny", "small", "medium")
log = logging.getLogger("ocrsvc")


class OcrUnavailable(Exception):
    """Layanan PaddleOCR belum dipasang / tidak berjalan."""


class OcrError(Exception):
    """Gambar gagal dibaca."""


# ============================================================================ klien (dipakai bot)
def recognize(data: bytes, timeout: float = 120) -> dict:
    req = urllib.request.Request(OCR_URL + "/ocr", data=data, method="POST",
                                 headers={"Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("error", "")
        except Exception:
            msg = ""
        if e.code == 503:
            raise OcrUnavailable(msg or "model belum siap") from e
        raise OcrError(msg or f"HTTP {e.code}") from e
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
        raise OcrUnavailable(str(e)) from e


def available(timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(OCR_URL + "/healthz", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


# ============================================================================ server
class Engine:
    def __init__(self):
        tier = (os.getenv("OCR_PADDLE_MODEL", "medium").strip() or "medium").lower()
        self.tier = tier if tier in TIERS else "medium"
        # 0 = model selalu siaga di memori (bawaan: foto langsung dibaca tanpa jeda memuat model)
        self.idle_sec = int(float(os.getenv("OCR_IDLE_MIN", "0") or 0) * 60)
        self.model = None
        self.lock = threading.Lock()
        self.last_used = 0.0
        threading.Thread(target=self._reaper, daemon=True).start()

    @property
    def name(self) -> str:
        return f"PP-OCRv6_{self.tier}"

    def load(self):
        if self.model is None:
            try:
                from paddleocr import PaddleOCR
            except Exception as e:  # noqa: BLE001
                _fatal(f"impor PaddleOCR gagal: {type(e).__name__}: {e}")
                raise

            t0 = time.time()
            log.info("Memuat %s (unduh otomatis bila belum ada)…", self.name)
            self.model = PaddleOCR(
                text_detection_model_name=f"PP-OCRv6_{self.tier}_det",
                text_recognition_model_name=f"PP-OCRv6_{self.tier}_rec",
                use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False,
                engine="onnxruntime", device="cpu")
            log.info("Model siap dalam %.1f dtk", time.time() - t0)
        self.last_used = time.time()
        return self.model

    def recognize(self, data: bytes) -> dict:
        import cv2
        import numpy as np

        img = _decode(data, cv2, np)
        with self.lock:
            model = self.load()
            t0 = time.time()
            out = model.predict(img)
            self.last_used = time.time()
        items = []
        for res in out or []:
            texts = list(res.get("rec_texts") or [])
            scores = list(res.get("rec_scores") or [])
            polys = list(res.get("rec_polys") or [])
            for i, txt in enumerate(texts):
                if not str(txt).strip() or i >= len(polys):
                    continue
                poly = [[float(p[0]), float(p[1])] for p in np.asarray(polys[i]).reshape(-1, 2)]
                items.append({"text": str(txt), "score": float(scores[i]) if i < len(scores) else 0.0, "poly": poly})
        h, w = img.shape[:2]
        return {"items": items, "size": [int(w), int(h)], "seconds": round(time.time() - t0, 2), "model": self.name}

    def _reaper(self):
        # PaddleX tidak bisa memuat ulang model di proses yang sama, jadi "melepas model" = keluar dari proses;
        # systemd menyalakannya lagi (tanpa model, hemat RAM) dan model dimuat saat ada foto berikutnya.
        while True:
            time.sleep(60)
            if self.idle_sec > 0 and self.model is not None and time.time() - self.last_used > self.idle_sec:
                with self.lock:
                    if time.time() - self.last_used > self.idle_sec:
                        log.info("Tidak dipakai %d menit: proses dimulai ulang untuk melepas RAM", self.idle_sec // 60)
                        os._exit(0)


def _decode(data: bytes, cv2, np):
    """Bytes -> gambar BGR, dengan orientasi EXIF foto HP diterapkan."""
    try:
        import io

        from PIL import Image, ImageOps

        im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
    except Exception:
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("bukan gambar")
        return img


ENGINE: Engine | None = None
LAST_ERROR = ""


def _fatal(msg: str):
    """Catat penyebab ASLI kegagalan, lalu mulai ulang proses beberapa detik kemudian (PaddleX tidak bisa
    diinisialisasi dua kali dalam satu proses — percobaan ulang di proses yang sama selalu gagal)."""
    global LAST_ERROR
    LAST_ERROR = msg[:500]
    log.error("PENYEBAB: %s", LAST_ERROR)
    try:
        (BASE_DIR / "data" / "paddleocr").mkdir(parents=True, exist_ok=True)
        (BASE_DIR / "data" / "paddleocr" / "last_error.txt").write_text(
            time.strftime("%Y-%m-%d %H:%M:%S ") + LAST_ERROR + "\n")
    except OSError:
        pass
    threading.Timer(3.0, lambda: os._exit(3)).start()


class Handler(BaseHTTPRequestHandler):
    server_version = "financebot-ocr"
    timeout = 180

    def log_message(self, fmt, *args):
        log.debug(fmt, *args)

    def _json(self, code: int, obj: dict):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/healthz":
            return self._json(200, {"ok": True, "model": ENGINE.name, "loaded": ENGINE.model is not None})
        if self.path == "/warmup":
            try:
                with ENGINE.lock:
                    ENGINE.load()
            except Exception as e:  # noqa: BLE001
                if not LAST_ERROR:
                    _fatal(f"{type(e).__name__}: {e}")
                return self._json(500, {"error": f"Model gagal dimuat: {LAST_ERROR}"[:500]})
            return self._json(200, {"ok": True, "model": ENGINE.name})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/ocr":
            return self._json(404, {"error": "not found"})
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BYTES:
            return self._json(413, {"error": "gambar kosong atau terlalu besar"})
        data = self.rfile.read(n)
        try:
            with ENGINE.lock:
                ENGINE.load()
        except Exception as e:  # noqa: BLE001
            log.exception("Model gagal dimuat")
            if not LAST_ERROR:
                _fatal(f"{type(e).__name__}: {e}")
            return self._json(503, {"error": f"model OCR belum bisa dimuat: {LAST_ERROR}"[:500]})
        try:
            res = ENGINE.recognize(data)
        except Exception as e:  # noqa: BLE001
            log.exception("OCR gagal")
            return self._json(422, {"error": f"gambar tidak bisa dibaca ({type(e).__name__})"})
        log.info("OCR %dx%d: %d potongan teks dalam %.2f dtk", *res["size"], len(res["items"]), res["seconds"])
        self._json(200, res)


def serve():
    global ENGINE
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s ocr: %(message)s")
    ENGINE = Engine()
    if os.getenv("OCR_PRELOAD", "1") != "0":     # muat model sejak awal supaya foto pertama tidak menunggu
        def _preload():
            try:
                with ENGINE.lock:
                    ENGINE.load()
            except Exception as e:  # noqa: BLE001
                if not LAST_ERROR:
                    _fatal(f"{type(e).__name__}: {e}")
        threading.Thread(target=_preload, daemon=True).start()
    port = int(OCR_URL.rsplit(":", 1)[-1].split("/")[0])
    host = os.getenv("OCR_BIND", "127.0.0.1")      # Docker: 0.0.0.0 (hanya di jaringan internal compose)
    httpd = ThreadingHTTPServer((host, port), Handler)
    log.info("Layanan OCR siap di %s:%d (%s)", host, port, ENGINE.name)
    httpd.serve_forever()


if __name__ == "__main__":
    serve()

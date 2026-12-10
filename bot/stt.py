"""Layanan pengenal suara (speech-to-text) bersama untuk semua bot di VPS.

Model Whisper (faster-whisper, berjalan lokal di CPU, gratis) dimuat SATU kali di proses ini dan dipakai
bersama oleh bot utama + bot tambahan, supaya RAM tidak terpakai tiga kali. Model dilepas dari memori
setelah lama tidak dipakai, dan dimuat lagi otomatis saat ada pesan suara berikutnya.

    Server : python -m bot.stt          (layanan systemd: financebot-stt; aktifkan: sudo financebot suara)
    Klien  : stt.transcribe(audio_bytes) -> teks

Hanya mendengarkan 127.0.0.1. Tidak ada data yang dikirim ke luar VPS.
"""
from __future__ import annotations

import gc
import json
import logging
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
try:  # pengaturan dari .env bot utama (VOICE_MODEL, STT_PORT, ...)
    from dotenv import load_dotenv

    load_dotenv(os.getenv("FINANCEBOT_ENV") or BASE_DIR / ".env")
except ImportError:
    pass

STT_URL = (os.getenv("STT_URL", "").strip() or f"http://127.0.0.1:{os.getenv('STT_PORT', '8099')}").rstrip("/")
MAX_BYTES = 15 * 1024 * 1024
PROMPT = ("Catatan keuangan. Makan siang 25 ribu, kopi 18 ribu, bensin 50 ribu, parkir 5 ribu, gaji 5 juta, "
          "transfer 500 ribu dari BCA ke GoPay, top up OVO, DANA, ShopeePay, Mandiri, BRI, BNI, Indomaret, "
          "Alfamart, Tokopedia, Shopee, Grab, Gojek, kemarin, tanggal 3 Desember.")

log = logging.getLogger("stt")


class SttUnavailable(Exception):
    """Layanan suara belum dipasang / tidak berjalan."""


class SttError(Exception):
    """Audio gagal dibaca."""


# ============================================================================ klien (dipakai bot)
def transcribe(data: bytes, timeout: float = 240) -> dict:
    """Kirim audio ke layanan lokal. Return {"text", "seconds", "language"}."""
    req = urllib.request.Request(STT_URL + "/transcribe", data=data, method="POST",
                                 headers={"Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("error", "")
        except Exception:
            msg = ""
        raise SttError(msg or f"HTTP {e.code}") from e
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
        raise SttUnavailable(str(e)) from e


def available(timeout: float = 2) -> bool:
    try:
        with urllib.request.urlopen(STT_URL + "/healthz", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


# ============================================================================ server
class Engine:
    def __init__(self):
        self.model_name = os.getenv("VOICE_MODEL", "small").strip() or "small"
        # 0 = model selalu siaga (bawaan): pesan suara langsung diproses tanpa jeda memuat model
        self.idle_sec = int(float(os.getenv("VOICE_IDLE_MIN", "0") or 0) * 60)
        self.beam = max(1, int(os.getenv("VOICE_BEAM", "1") or 1))
        self.threads = int(os.getenv("VOICE_THREADS", "0") or 0) or max(1, (os.cpu_count() or 2))
        self.cache = os.getenv("VOICE_CACHE", "").strip() or str(BASE_DIR / "data" / "whisper")
        self.model = None
        self.lock = threading.Lock()
        self.last_used = 0.0
        threading.Thread(target=self._reaper, daemon=True).start()

    def load(self):
        if self.model is None:
            from faster_whisper import WhisperModel

            t0 = time.time()
            log.info("Memuat model Whisper '%s' (unduh otomatis bila belum ada)…", self.model_name)
            self.model = WhisperModel(self.model_name, device="cpu", compute_type="int8",
                                      cpu_threads=self.threads, download_root=self.cache)
            log.info("Model siap dalam %.1f dtk", time.time() - t0)
        self.last_used = time.time()
        return self.model

    def transcribe(self, path: str) -> dict:
        t_wait = time.time()
        with self.lock:
            t_load = time.time()
            was_loaded = self.model is not None
            model = self.load()
            t0 = time.time()
            segs, info = model.transcribe(path, language="id", beam_size=self.beam, vad_filter=True,
                                          initial_prompt=PROMPT, condition_on_previous_text=False,
                                          without_timestamps=True)
            text = " ".join(s.text.strip() for s in segs).strip()
            self.last_used = time.time()
            res = {"text": text, "seconds": round(time.time() - t0, 1),
                   "load_seconds": 0.0 if was_loaded else round(t0 - t_load, 1),
                   "wait_seconds": round(t_load - t_wait, 1),
                   "duration": round(getattr(info, "duration", 0) or 0, 1), "model": self.model_name}
        log.info("Suara %.1f dtk: antre %.1f + muat model %.1f + transkripsi %.1f dtk", res["duration"],
                 res["wait_seconds"], res["load_seconds"], res["seconds"])
        return res

    def _reaper(self):
        while True:
            time.sleep(60)
            if self.idle_sec > 0 and self.model is not None and time.time() - self.last_used > self.idle_sec:
                with self.lock:
                    if self.model is not None and time.time() - self.last_used > self.idle_sec:
                        self.model = None
                        gc.collect()
                        log.info("Model dilepas dari memori (tidak dipakai %d menit)", self.idle_sec // 60)


ENGINE: Engine | None = None


class Handler(BaseHTTPRequestHandler):
    server_version = "financebot-stt"
    timeout = 300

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
            return self._json(200, {"ok": True, "model": ENGINE.model_name, "loaded": ENGINE.model is not None})
        if self.path == "/warmup":   # unduh + muat model sekarang (dipakai `financebot suara`)
            try:
                ENGINE.load()
            except Exception as e:  # noqa: BLE001
                return self._json(500, {"error": f"Model gagal dimuat: {e}"})
            return self._json(200, {"ok": True, "model": ENGINE.model_name})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/transcribe":
            return self._json(404, {"error": "not found"})
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BYTES:
            return self._json(413, {"error": "Audio kosong atau terlalu besar"})
        data = self.rfile.read(n)
        try:
            with ENGINE.lock:
                ENGINE.load()
        except Exception as e:  # noqa: BLE001
            log.exception("Model gagal dimuat")
            return self._json(503, {"error": f"model suara belum bisa dimuat di server ({type(e).__name__}). "
                                             "Admin: sudo financebot suara status"})
        with tempfile.NamedTemporaryFile(suffix=".audio", delete=True) as f:
            f.write(data)
            f.flush()
            try:
                res = ENGINE.transcribe(f.name)
            except Exception as e:  # noqa: BLE001
                log.exception("Transkripsi gagal")
                return self._json(422, {"error": f"Audio tidak bisa dibaca ({type(e).__name__})"})
        log.info("Transkripsi %.1f dtk audio dalam %.1f dtk", res["duration"], res["seconds"])
        self._json(200, res)


def serve():
    global ENGINE
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s stt: %(message)s")
    ENGINE = Engine()
    if os.getenv("VOICE_PRELOAD", "1") != "0":   # muat model sejak awal: pesan suara pertama tidak menunggu
        def _preload():
            try:
                with ENGINE.lock:
                    ENGINE.load()
            except Exception:  # noqa: BLE001
                log.exception("Model suara gagal dimuat saat layanan menyala")
        threading.Thread(target=_preload, daemon=True).start()
    port = int(STT_URL.rsplit(":", 1)[-1].split("/")[0])
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    log.info("Layanan suara siap di 127.0.0.1:%d (model %s, %d thread)", port, ENGINE.model_name, ENGINE.threads)
    httpd.serve_forever()


if __name__ == "__main__":
    serve()

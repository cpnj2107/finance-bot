"""OCR foto & PDF memakai PaddleOCR (PP-OCRv6) — satu-satunya mesin OCR bot.

- Gambar (JPG/PNG/WebP/screenshot): dikirim ke layanan PaddleOCR lokal (financebot-ocr, bot/ocrsvc.py) yang
  mengembalikan potongan teks berkoordinat; potongan disusun ulang menjadi baris (toleran foto miring).
- PDF: teks diambil langsung (invoice digital); PDF hasil scan dirender per halaman lalu dibaca PaddleOCR.

Bila layanan PaddleOCR tidak berjalan, OcrUnavailable dilempar — pemanggil menampilkan pesan yang jelas
(tidak ada mesin cadangan).
"""
from __future__ import annotations

import hashlib
import io
import logging
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from .ocrsvc import OcrError, OcrUnavailable  # noqa: F401  (diekspor untuk pemanggil)

log = logging.getLogger(__name__)
LOW_RES_SIDE = 600   # sisi terpendek < 600 px = foto kecil (screenshot diperkecil, foto dari jauh)
UNAVAILABLE_MSG = ("Pembaca struk (PaddleOCR) sedang tidak aktif atau baru dimulai ulang. Coba kirim lagi "
                   "sebentar lagi, atau catat manual (mis. <code>belanja 25rb</code>).")


@dataclass
class OCRResult:
    text: str
    confidence: float
    image_hash: str
    method: str
    # hasil baca (teks, keyakinan, cara) — dipakai receipt_parser.parse_ocr
    variants: list = field(default_factory=list)
    size: tuple = (0, 0)
    low_res: bool = False


def perceptual_hash(data: bytes) -> str:
    """dHash 64-bit: gambar sama yang dikirim ulang/dikompres tetap terdeteksi duplikat."""
    try:
        img = Image.open(io.BytesIO(data)).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
        px = np.asarray(img, dtype=np.int16)
        bits = (px[:, 1:] > px[:, :-1]).flatten()
        return "%016x" % int("".join("1" if b else "0" for b in bits), 2)
    except Exception:
        return hashlib.sha1(data).hexdigest()[:16]


def lines_from_items(items: list[dict]) -> list[str]:
    """Susun potongan teks PaddleOCR (teks + poligon) menjadi baris, toleran foto miring.

    Sudut kemiringan diperkirakan dari tepi atas kotak-kotak yang lebar; semua titik tengah diputar balik
    dengan sudut itu, lalu potongan yang sejajar digabung menjadi satu baris (kiri -> kanan). Dengan begitu
    "Total Belanja" dan "27,000" yang berjauhan di kanan tetap jatuh di baris yang sama."""
    boxes = []
    for it in items or []:
        pts = np.asarray(it.get("poly") or [], dtype=float).reshape(-1, 2)
        txt = str(it.get("text") or "").strip()
        if len(pts) < 4 or not txt:
            continue
        xs, ys = pts[:, 0], pts[:, 1]
        w = float(np.hypot(*(pts[1] - pts[0])))
        h = float(np.hypot(*(pts[3] - pts[0]))) or float(ys.max() - ys.min()) or 1.0
        boxes.append({"text": txt, "cx": float(xs.mean()), "cy": float(ys.mean()), "h": h, "w": w,
                      "ang": float(np.arctan2(pts[1][1] - pts[0][1], pts[1][0] - pts[0][0]))})
    if not boxes:
        return []
    wide = [b["ang"] for b in boxes if b["w"] > 2.5 * b["h"]]
    theta = float(np.median(wide)) if wide else 0.0
    if abs(theta) > np.radians(20):
        theta = 0.0
    c, s_ = np.cos(theta), np.sin(theta)
    for b in boxes:
        b["x"] = b["cx"] * c + b["cy"] * s_
        b["y"] = -b["cx"] * s_ + b["cy"] * c
    med_h = float(np.median([b["h"] for b in boxes]))
    rows: list[list[dict]] = []
    for b in sorted(boxes, key=lambda b: b["y"]):
        if rows and abs(b["y"] - np.mean([r["y"] for r in rows[-1]])) < 0.55 * med_h:
            rows[-1].append(b)
        else:
            rows.append([b])
    return [" ".join(b["text"] for b in sorted(r, key=lambda b: b["x"])) for r in rows]


def ocr_paddle(data: bytes) -> OCRResult:
    """OCR lewat layanan PaddleOCR lokal (PP-OCRv6). Melempar OcrUnavailable bila layanan mati."""
    from . import ocrsvc

    res = ocrsvc.recognize(data)
    items = res.get("items") or []
    text = "\n".join(lines_from_items(items))
    conf = (sum(it.get("score", 0) for it in items) / len(items) * 100) if items else 0.0
    w, h = (res.get("size") or [0, 0])[:2]
    return OCRResult(text=text, confidence=conf, image_hash=perceptual_hash(data),
                     method=f"paddle:{res.get('model', 'PP-OCRv6')}", variants=[(text, conf, "paddle")],
                     size=(w, h), low_res=min(w, h) < LOW_RES_SIDE if w and h else False)


def ocr_pdf(data: bytes) -> OCRResult:
    import pdfplumber

    texts: list[str] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = pdf.pages[:5]
        for p in pages:
            texts.append(p.extract_text(layout=False) or "")
        joined = "\n".join(texts).strip()
        if len(joined) > 30:
            return OCRResult(joined, 99.0, hashlib.sha1(data).hexdigest()[:16], "pdf-text")
        # PDF hasil scan -> render per halaman -> PaddleOCR
        out, confs = [], []
        for p in pages:
            pil = p.to_image(resolution=200).original
            buf = io.BytesIO()
            pil.convert("RGB").save(buf, format="JPEG", quality=90)
            r = ocr_paddle(buf.getvalue())
            out.append(r.text)
            confs.append(r.confidence)
    return OCRResult("\n".join(out), sum(confs) / max(1, len(confs)),
                     hashlib.sha1(data).hexdigest()[:16], "pdf-paddle")


def extract_text(data: bytes, filename: str = "", mime: str = "") -> OCRResult:
    """Teks dari foto/PDF. Melempar OcrUnavailable / OcrError bila PaddleOCR tidak bisa membaca."""
    if data[:4] == b"%PDF" or filename.lower().endswith(".pdf") or mime == "application/pdf":
        return ocr_pdf(data)
    return ocr_paddle(data)

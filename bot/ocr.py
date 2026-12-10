"""OCR gratis & offline memakai Tesseract + OpenCV.

- Gambar (JPG/PNG/WebP/screenshot): beberapa varian preprocessing dijalankan,
  hasil dengan confidence tertinggi dipakai.
- PDF: teks diambil langsung (invoice digital); jika hasil kosong (PDF hasil scan),
  halaman dirender ke gambar lalu di-OCR.
"""
from __future__ import annotations

import hashlib
import logging
import os
import io
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageOps

from . import config


def _find_tesseract():
    """Cari tesseract.exe di lokasi instalasi umum Windows (berguna saat berjalan di background)."""
    import os
    import shutil

    custom = os.getenv("TESSERACT_CMD")
    if custom:
        pytesseract.pytesseract.tesseract_cmd = custom
        return
    if shutil.which("tesseract"):
        return
    for p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
              os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe")):
        if os.path.isfile(p):
            pytesseract.pytesseract.tesseract_cmd = p
            return


_find_tesseract()


@dataclass
class OCRResult:
    text: str
    confidence: float
    image_hash: str
    method: str
    # semua hasil baca (teks, keyakinan, cara) -> nominal & tanggal ditentukan lewat voting (receipt_parser.parse_ocr)
    variants: list = field(default_factory=list)
    size: tuple = (0, 0)
    low_res: bool = False


log = logging.getLogger(__name__)
LOW_RES_SIDE = 600
# Tesseract memakai OpenMP: di VPS kecil, beberapa proses yang masing-masing memakai semua core justru saling
# memperlambat. Satu thread per proses + beberapa proses paralel jauh lebih cepat.
os.environ.setdefault("OMP_THREAD_LIMIT", "1")
OCR_WORKERS = max(1, min(3, os.cpu_count() or 2))   # sisi terpendek < 600 px = foto kecil (screenshot diperkecil, foto dari jauh)


def _load(data: bytes) -> np.ndarray:
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img).convert("RGB")
    return cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)


def perceptual_hash(data: bytes) -> str:
    """dHash 64-bit: gambar sama yang dikirim ulang/dikompres tetap terdeteksi duplikat."""
    try:
        img = Image.open(io.BytesIO(data)).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
        px = np.asarray(img, dtype=np.int16)
        bits = (px[:, 1:] > px[:, :-1]).flatten()
        return "%016x" % int("".join("1" if b else "0" for b in bits), 2)
    except Exception:
        return hashlib.sha1(data).hexdigest()[:16]


def _skew_score(bw: np.ndarray, angle: float) -> float:
    h, w = bw.shape
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    r = cv2.warpAffine(bw, M, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
    return float(np.var(np.diff(r.sum(axis=1, dtype=np.float64))))


def _deskew(gray: np.ndarray) -> np.ndarray:
    """Luruskan foto miring dengan profil proyeksi: pilih sudut (±12°) yang membuat baris teks paling rata.
    Tidak terpengaruh tekstur latar belakang (karpet, meja) seperti metode minAreaRect."""
    try:
        h, w = gray.shape
        s = 800 / max(h, w)
        g = cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else gray
        bw = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)
        base = _skew_score(bw, 0.0)
        best, angle = base, 0.0
        for a in np.arange(-12, 12.001, 0.5):
            sc = _skew_score(bw, float(a))
            if sc > best:
                best, angle = sc, float(a)
        for a in np.arange(angle - 0.4, angle + 0.401, 0.1):
            sc = _skew_score(bw, float(a))
            if sc > best:
                best, angle = sc, float(a)
        if abs(angle) < 0.4 or best < base * 1.03:
            return gray
        M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
        cos, sin = abs(M[0, 0]), abs(M[0, 1])
        nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
        M[0, 2] += nw / 2 - w / 2
        M[1, 2] += nh / 2 - h / 2
        return cv2.warpAffine(gray, M, (nw, nh), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    except Exception:
        return gray


def _variants(bgr: np.ndarray) -> list[tuple[str, np.ndarray]]:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    # skala agar tinggi huruf cukup besar untuk Tesseract
    target_w = 1400 if w < 1400 else min(w, 2200)
    scale = target_w / w
    if abs(scale - 1) > 0.05:
        gray = cv2.resize(gray, None, fx=scale, fy=scale,
                          interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
    # mode gelap (screenshot dark mode) -> balik warna
    if gray.mean() < 110:
        gray = cv2.bitwise_not(gray)
    gray = _deskew(gray)
    den = cv2.fastNlMeansDenoising(gray, None, 10, 7, 21) if gray.size < 6_000_000 else gray
    otsu = cv2.threshold(den, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]
    adaptive = cv2.adaptiveThreshold(den, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15)
    return [("gray", gray), ("otsu", otsu), ("adaptive", adaptive)]


def _run(img: np.ndarray, psm: int) -> tuple[str, float]:
    cfg = f"--oem 1 --psm {psm} -c preserve_interword_spaces=1"
    data = pytesseract.image_to_data(img, lang=config.OCR_LANG, config=cfg, output_type=pytesseract.Output.DICT)
    confs = [float(c) for c, t in zip(data["conf"], data["text"]) if t.strip() and float(c) >= 0]
    conf = sum(confs) / len(confs) if confs else 0.0
    # susun ulang teks per baris
    lines: dict[tuple, list[str]] = {}
    for i, word in enumerate(data["text"]):
        if not word.strip():
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)
    text = "\n".join(" ".join(ws) for _, ws in sorted(lines.items()))
    # bonus kecil untuk teks yang memuat angka rupiah (yang kita butuhkan)
    return text, conf


def _sharpen(gray: np.ndarray, amount: float = 1.2, sigma: float = 1.5) -> np.ndarray:
    blur = cv2.GaussianBlur(gray, (0, 0), sigma)
    return cv2.addWeighted(gray, 1 + amount, blur, -amount, 0)


def _lowres_variants(bgr: np.ndarray) -> list[tuple[str, np.ndarray]]:
    """Varian tambahan untuk foto kecil: diperbesar bertahap (Lanczos) lalu dipertajam."""
    g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    if g.mean() < 110:
        g = cv2.bitwise_not(g)
    w = g.shape[1]
    s = 1400 / w
    lanczos = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_LANCZOS4)
    two = cv2.resize(cv2.resize(g, None, fx=2, fy=2, interpolation=cv2.INTER_LANCZOS4), None,
                     fx=s / 2, fy=s / 2, interpolation=cv2.INTER_LANCZOS4)
    two = _sharpen(two, 1.0, 1.5)
    three = _sharpen(cv2.resize(g, None, fx=3, fy=3, interpolation=cv2.INTER_LANCZOS4))
    return [("lanczos+tajam", _sharpen(lanczos, 1.5, 2)),
            ("2tahap+tajam", two),
            ("2tahap+otsu", cv2.threshold(two, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]),
            ("3x+tajam", three)]


def _agreed(results: list[tuple[str, float, str]]) -> bool:
    from .receipt_parser import parse_receipt

    amounts: dict[float, int] = {}
    has_date = False
    for text, _conf, _m in results:
        r = parse_receipt(text)
        if r.amount:
            amounts[round(r.amount, 2)] = amounts.get(round(r.amount, 2), 0) + 1
        has_date = has_date or r.date is not None
    return has_date and any(n >= 2 for n in amounts.values())


def ocr_image(data: bytes) -> OCRResult:
    bgr = _load(data)
    h, w = bgr.shape[:2]
    low = min(h, w) < LOW_RES_SIDE
    variants = _variants(bgr) + (_lowres_variants(bgr) if low else [])
    jobs = [(name, img, psm) for name, img in variants for psm in (4, 6)]
    results: list[tuple[str, float, str]] = []

    def run(job):
        name, img, psm = job
        try:
            text, conf = _run(img, psm)
        except pytesseract.TesseractError:
            return None
        return text, conf, f"{name}/psm{psm}"

    # psm 4 (kolom) dulu untuk semua varian, baru psm 6
    jobs.sort(key=lambda j: j[2] != 4)
    with ThreadPoolExecutor(max_workers=OCR_WORKERS) as ex:
        if low:
            # foto kecil: baca dengan semua varian (paralel), hasil akhirnya divoting
            results = [r for r in ex.map(run, jobs) if r]
        else:
            for i in range(0, len(jobs), OCR_WORKERS):
                results += [r for r in ex.map(run, jobs[i:i + OCR_WORKERS]) if r]
                if _agreed(results):     # dua hasil baca sepakat soal nominal + tanggal ada -> cukup
                    break
    best = max(results, key=lambda r: r[1] + min(len(r[0]), 400) / 40, default=("", 0.0, ""))
    return OCRResult(text=best[0], confidence=best[1], image_hash=perceptual_hash(data), method=best[2],
                     variants=results, size=(w, h), low_res=low)


def ocr_pdf(data: bytes, engine: str | None = None) -> OCRResult:
    import pdfplumber

    texts: list[str] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = pdf.pages[:5]
        for p in pages:
            t = p.extract_text(layout=False) or ""
            texts.append(t)
        joined = "\n".join(texts).strip()
        if len(joined) > 30:
            return OCRResult(joined, 99.0, hashlib.sha1(data).hexdigest()[:16], "pdf-text")
        # PDF hasil scan -> render
        out, confs = [], []
        for p in pages:
            pil = p.to_image(resolution=250).original
            buf = io.BytesIO()
            pil.save(buf, format="PNG")
            r = _image_engine(buf.getvalue(), engine)
            out.append(r.text)
            confs.append(r.confidence)
    return OCRResult("\n".join(out), sum(confs) / max(1, len(confs)),
                     hashlib.sha1(data).hexdigest()[:16], "pdf-ocr")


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
    """OCR lewat layanan PaddleOCR lokal (PP-OCRv6). Melempar ocrsvc.OcrUnavailable bila layanan mati."""
    from . import ocrsvc

    res = ocrsvc.recognize(data)
    items = res.get("items") or []
    text = "\n".join(lines_from_items(items))
    conf = (sum(it.get("score", 0) for it in items) / len(items) * 100) if items else 0.0
    w, h = (res.get("size") or [0, 0])[:2]
    return OCRResult(text=text, confidence=conf, image_hash=perceptual_hash(data),
                     method=f"paddle:{res.get('model', 'PP-OCRv6')}", variants=[(text, conf, "paddle")],
                     size=(w, h), low_res=min(w, h) < LOW_RES_SIDE if w and h else False)


def _combine(pres: OCRResult, tres: OCRResult) -> OCRResult:
    """Hasil PaddleOCR dihitung dua kali dalam voting, ditambah semua varian Tesseract."""
    tres.variants = [pres.variants[0], (pres.text, pres.confidence, "paddle#2")] + list(tres.variants)
    if pres.text.strip():
        tres.text, tres.confidence, tres.method = pres.text, pres.confidence, pres.method + "+tesseract"
    return tres


def _paddle_sure(pres: OCRResult) -> bool:
    """PaddleOCR cukup yakin: nominal ditemukan dari baris yang jelas dan keyakinan parser tinggi."""
    from .receipt_parser import parse_receipt

    r = parse_receipt(pres.text)
    return bool(r.amount) and r.confidence >= 0.6 and not r.alternatives and pres.confidence >= 75


def _image_engine(data: bytes, engine: str | None = None) -> OCRResult:
    engine = (engine or config.OCR_ENGINE or "tesseract").lower()
    if engine not in ("paddle", "gabungan"):
        return ocr_image(data)
    from . import ocrsvc

    try:
        pres = ocr_paddle(data)
    except (ocrsvc.OcrUnavailable, ocrsvc.OcrError) as e:
        log.warning("PaddleOCR tidak tersedia (%s); memakai Tesseract", e)
        return ocr_image(data)
    if engine == "paddle" and _paddle_sure(pres):
        return pres                       # cepat: PaddleOCR yakin
    # gabungan, atau PaddleOCR ragu -> diperiksa ulang bersama Tesseract (voting)
    return _combine(pres, ocr_image(data))


def extract_text(data: bytes, filename: str = "", mime: str = "", engine: str | None = None) -> OCRResult:
    """engine: tesseract | paddle (PaddleOCR; Tesseract ikut membantu hanya bila ragu) | gabungan (selalu
    keduanya). Bawaan dari OCR_ENGINE di .env. Bila layanan PaddleOCR mati, otomatis Tesseract."""
    if data[:4] == b"%PDF" or filename.lower().endswith(".pdf") or mime == "application/pdf":
        return ocr_pdf(data, engine)
    return _image_engine(data, engine)

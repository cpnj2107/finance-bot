"""Uji banding mesin OCR pada foto struk yang SUDAH tersimpan di bot.

Kunci jawabannya adalah nominal & tanggal transaksi yang sudah dikonfirmasi pengguna (setelah dikoreksi bila
perlu), jadi tidak perlu melabeli foto sendiri. Struk yang dipecah per kategori dijumlahkan kembali.

    sudo financebot ocr-banding                 # bot utama, 30 struk terbaru
    sudo financebot ocr-banding crabby 50       # bot tambahan "crabby", 50 struk
    sudo financebot ocr-banding /folder/foto    # folder bebas; kunci jawaban opsional dari nama file:
                                                #   alfamidi_27000_2026-12-10.jpg

Hasil hanya ditampilkan di layar VPS (tidak dikirim ke mana pun).
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ENGINES = ("tesseract", "paddle")
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


@dataclass
class Case:
    path: Path
    amount: float | None = None
    date: date | None = None
    label: str = ""


@dataclass
class Score:
    n: int = 0
    amount_ok: int = 0
    date_ok: int = 0
    amount_n: int = 0
    date_n: int = 0
    secs: list = field(default_factory=list)
    errors: int = 0


def cases_from_db(limit: int) -> list[Case]:
    from . import config
    from .db import DB

    db = DB(config.DB_PATH)
    rows = db.q("SELECT receipt_path, user_id, SUM(amount) amt, MIN(date) d, MAX(note) note FROM transactions "
                "WHERE receipt_path IS NOT NULL AND receipt_path <> '' AND type IN ('expense','income') "
                "GROUP BY receipt_path ORDER BY MAX(id) DESC LIMIT ?", (limit,))
    out = []
    for r in rows:
        p = Path(r["receipt_path"])
        if not p.exists():   # path lama (VPS/OS lain) -> cari ulang di folder struk
            p = config.RECEIPT_DIR / str(r["user_id"]) / p.name
        if p.exists() and p.suffix.lower() in IMG_EXT:
            out.append(Case(p, float(r["amt"]), date.fromisoformat(r["d"]), (r["note"] or "")[:22]))
    return out


def cases_from_folder(folder: Path, limit: int) -> list[Case]:
    out = []
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() not in IMG_EXT:
            continue
        c = Case(p, label=p.stem[:22])
        m = re.search(r"_(\d{3,10})(?:_(\d{4}-\d{2}-\d{2}))?$", p.stem)
        if m:
            c.amount = float(m.group(1))
            c.date = date.fromisoformat(m.group(2)) if m.group(2) else None
        out.append(c)
    return out[:limit]


def run_engine(data: bytes, name: str, engine: str):
    """Jalankan satu mesin TANPA cadangan otomatis (PaddleOCR gagal = gagal, bukan diam-diam Tesseract)."""
    from .ocr import ocr_image, ocr_paddle
    from .receipt_parser import parse_ocr

    t0 = time.time()
    res = ocr_paddle(data) if engine == "paddle" else ocr_image(data)
    return parse_ocr(res), time.time() - t0, engine


def _fmt_amt(v):
    return "-" if v is None else f"{v:,.0f}".replace(",", ".")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Uji banding OCR Tesseract vs PaddleOCR (PP-OCRv6)")
    ap.add_argument("sumber", nargs="?", default="", help="folder foto (bawaan: struk tersimpan di bot)")
    ap.add_argument("--maks", type=int, default=30)
    a = ap.parse_args(argv)

    from . import ocrsvc

    cases = cases_from_folder(Path(a.sumber), a.maks) if a.sumber and Path(a.sumber).is_dir() \
        else cases_from_db(a.maks)
    if not cases:
        print("Belum ada foto struk tersimpan. Kirim beberapa foto struk ke bot (lalu Simpan), atau tunjuk folder foto.")
        return 1
    engines = list(ENGINES)
    if not ocrsvc.available():
        print("⚠️  Layanan PaddleOCR belum aktif — hanya Tesseract yang diuji. Aktifkan: sudo financebot ocr-paddle\n")
        engines = ["tesseract"]
    else:
        try:   # pastikan model benar-benar bisa dimuat sebelum menguji
            ocrsvc.recognize(cases[0].path.read_bytes(), timeout=900)
        except (ocrsvc.OcrUnavailable, ocrsvc.OcrError) as e:
            print(f"⚠️  PaddleOCR GAGAL memuat model: {e}\n    Hanya Tesseract yang diuji. Lihat penyebabnya: "
                  "journalctl -u financebot-ocr -n 80 --no-pager\n")
            engines = ["tesseract"]
    scores = {e: Score() for e in engines}
    head = f"{'Struk':24s} {'Kunci':>12s} {'':10s}" + "".join(f" | {e:^30s}" for e in engines)
    print(head)
    print("-" * len(head))
    for c in cases:
        data = c.path.read_bytes()
        cells = []
        for e in engines:
            sc = scores[e]
            try:
                r, dt, used = run_engine(data, c.path.name, e)
            except Exception as ex:  # noqa: BLE001
                sc.errors += 1
                cells.append(f"GAGAL {type(ex).__name__}"[:30])
                continue
            sc.n += 1
            sc.secs.append(dt)
            amt_ok = c.amount is not None and r.amount is not None and abs(r.amount - c.amount) < 1
            dt_ok = c.date is not None and r.date == c.date
            if c.amount is not None:
                sc.amount_n += 1
                sc.amount_ok += amt_ok
            if c.date is not None:
                sc.date_n += 1
                sc.date_ok += dt_ok
            mark = ("✅" if amt_ok else "❌") if c.amount is not None else "  "
            dmark = ("✅" if dt_ok else "❌") if c.date is not None else "  "
            cells.append(f"{mark}{_fmt_amt(r.amount):>11s} {dmark}{(r.date or '-')!s:>10s} {dt:4.1f}s")
        key_d = c.date.isoformat() if c.date else "-"
        print(f"{c.label:24s} {_fmt_amt(c.amount):>12s} {key_d:10s}" + "".join(f" | {x:30s}" for x in cells))
        sys.stdout.flush()
    print("\nRINGKASAN")
    for e, sc in scores.items():
        avg = sum(sc.secs) / len(sc.secs) if sc.secs else 0
        pa = f"{sc.amount_ok}/{sc.amount_n} ({sc.amount_ok / sc.amount_n * 100:.0f}%)" if sc.amount_n else "-"
        pd = f"{sc.date_ok}/{sc.date_n} ({sc.date_ok / sc.date_n * 100:.0f}%)" if sc.date_n else "-"
        err = f" · gagal/beralih {sc.errors}" if sc.errors else ""
        print(f"  {e:10s} nominal benar {pa:14s} tanggal benar {pd:14s} rata-rata {avg:4.1f} dtk/foto{err}")
    if len(engines) == 2 and scores["paddle"].errors >= max(1, len(cases) // 2):
        print("\n→ PaddleOCR sering gagal; perbandingan belum sah. Periksa: journalctl -u financebot-ocr -n 80 --no-pager")
    elif len(engines) == 2 and scores["tesseract"].amount_n:
        t, p = scores["tesseract"], scores["paddle"]
        if p.amount_ok > t.amount_ok:
            print("\n→ PaddleOCR lebih akurat untuk nominal. Jadikan bawaan: sudo financebot ocr-mesin gabungan")
        elif p.amount_ok == t.amount_ok:
            print("\n→ Akurasi nominal sama. Pilih yang lebih cepat, atau 'gabungan' untuk voting keduanya.")
        else:
            print("\n→ Tesseract (dengan voting) masih lebih akurat pada struk Anda. Biarkan bawaan.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

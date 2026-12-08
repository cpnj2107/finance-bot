"""Isi database contoh (data fiktif 4 bulan) untuk mencoba dashboard.

    python -m tests.demo_data data/demo.db
Lalu jalankan dashboard dengan DB_PATH=data/demo.db.
"""
from __future__ import annotations

import random
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path


def seed(db_path: str, uid: int = 777, name: str = "Pengguna Demo"):
    from bot import config
    from bot.db import DB, next_occurrence
    from bot.utils import today

    random.seed(42)
    db = DB(db_path)
    db.ensure_user(uid, name, uid)
    tunai = db.account_by_name(uid, "Tunai")["id"]
    db.run("UPDATE accounts SET initial_balance=? WHERE id=?", (850_000, tunai))
    bca = db.add_account(uid, "BCA", "bank", 6_500_000)
    dana = db.add_account(uid, "DANA", "ewallet", 250_000)
    gopay = db.add_account(uid, "GoPay", "ewallet", 120_000)
    db.set_default_account(uid, bca)

    cat = lambda n, t="expense": db.category_by_name(uid, n, t)["id"]  # noqa: E731
    t = today()
    start = date(t.year, t.month, 1) - timedelta(days=95)
    start = start.replace(day=1)

    daily = [("makan siang", "Makan & Minum", (18_000, 45_000), [tunai, gopay], .9),
             ("kopi", "Makan & Minum", (15_000, 38_000), [gopay, dana], .45),
             ("bensin pertalite", "Transportasi", (30_000, 60_000), [tunai], .35),
             ("parkir", "Transportasi", (2_000, 10_000), [tunai], .5),
             ("indomaret", "Belanja Harian", (25_000, 160_000), [dana, tunai], .3),
             ("gojek", "Transportasi", (12_000, 35_000), [gopay], .2),
             ("jajan anak", "Keluarga & Anak", (10_000, 30_000), [tunai], .3)]
    weekly = [("belanja superindo", "Belanja Harian", (250_000, 520_000), bca),
              ("makan malam keluarga", "Makan & Minum", (120_000, 320_000), bca)]
    d = start
    while d <= t:
        for note, c, (lo, hi), accs, p in daily:
            if random.random() < p:
                db.add_tx(uid, "expense", round(random.randint(lo, hi), -2), category_id=cat(c),
                          account_id=random.choice(accs), date_=d, note=note)
        if d.weekday() == 5:
            for note, c, (lo, hi), acc in weekly:
                db.add_tx(uid, "expense", round(random.randint(lo, hi), -3), category_id=cat(c), account_id=acc,
                          date_=d, note=note)
        if d.day == 1:
            db.add_tx(uid, "income", 8_500_000, category_id=cat("Gaji", "income"), account_id=bca, date_=d, note="gaji")
            db.add_tx(uid, "expense", 1_500_000, category_id=cat("Rumah"), account_id=bca, date_=d, note="sewa kontrakan")
            db.add_tx(uid, "transfer", 600_000, account_id=bca, to_account_id=dana, date_=d, note="Transfer BCA → DANA")
            db.add_tx(uid, "transfer", 1_200_000, account_id=bca, to_account_id=tunai, date_=d, note="Tarik tunai BCA")
            db.add_tx(uid, "transfer", 400_000, account_id=bca, to_account_id=gopay, date_=d, note="Top up GoPay")
        if d.day == 16:
            db.add_tx(uid, "transfer", 600_000, account_id=bca, to_account_id=tunai, date_=d, note="Tarik tunai BCA")
            db.add_tx(uid, "transfer", 300_000, account_id=bca, to_account_id=gopay, date_=d, note="Top up GoPay")
        if d.day == 3:
            db.add_tx(uid, "expense", 416_250, category_id=cat("Tagihan & Utilitas"), account_id=bca, date_=d,
                      note="IndiHome", merchant="IndiHome", source="ocr", ref_no=f"INV-{d:%Y%m}")
            db.add_tx(uid, "expense", 200_000, category_id=cat("Tagihan & Utilitas"), account_id=bca, date_=d,
                      note="token listrik PLN")
        if d.day == 10:
            db.add_tx(uid, "expense", 1_000_000, category_id=cat("Keluarga & Anak"), account_id=bca, date_=d,
                      note="kirim ortu Jogja")
        if d.day == 15 and random.random() < .7:
            db.add_tx(uid, "income", random.choice([750_000, 1_250_000, 2_000_000]),
                      category_id=cat("Freelance", "income"), account_id=bca, date_=d, note="honor freelance")
        if d.day == 20:
            db.add_tx(uid, "expense", random.choice([150_000, 300_000, 500_000]), category_id=cat("Sosial & Donasi"),
                      account_id=bca, date_=d, note="arisan / kondangan")
        if d.day == 25 and random.random() < .5:
            db.add_tx(uid, "expense", random.randint(150, 650) * 1000, category_id=cat("Hiburan & Gaya Hidup"),
                      account_id=bca, date_=d, note="belanja shopee")
        d += timedelta(days=1)

    # satu transaksi dengan bukti struk
    rdir = config.RECEIPT_DIR / str(uid)
    rdir.mkdir(parents=True, exist_ok=True)
    sample = Path(__file__).parent / "samples" / "struk_indomaret.jpg"
    if sample.exists():
        shutil.copy(sample, rdir / "demo_struk.jpg")
    else:  # repository Git tidak menyertakan gambar contoh: buat gambar sederhana
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (300, 200), "white")
        ImageDraw.Draw(img).text((20, 80), "INDOMARET  TOTAL 90.900", fill="black")
        img.save(rdir / "demo_struk.jpg", "JPEG")
    if True:
        db.add_tx(uid, "expense", 90_900, category_id=cat("Belanja Harian"), account_id=tunai, date_=t,
                  note="Indomaret", merchant="Indomaret", source="ocr", receipt_path=str(rdir / "demo_struk.jpg"))

    db.set_budget(uid, None, 7_000_000)
    db.set_budget(uid, cat("Makan & Minum"), 2_000_000)
    db.set_budget(uid, cat("Transportasi"), 800_000)
    db.set_budget(uid, cat("Belanja Harian"), 1_800_000)
    db.set_budget(uid, cat("Hiburan & Gaya Hidup"), 500_000)
    g = db.add_goal(uid, "Dana Darurat", 25_000_000, date(t.year + 1, 12, 31))
    db.goal_add(g, 7_250_000)
    g = db.add_goal(uid, "Laptop baru", 12_000_000, date(t.year + 1, 6, 30))
    db.goal_add(g, 3_100_000)
    db.add_debt(uid, "hutang", "Budi", 500_000, "beli ban", t + timedelta(days=2))
    db.add_debt(uid, "piutang", "Andi", 300_000, "pinjam buat bensin")
    db.add_recurring(uid, "expense", 1_500_000, cat("Rumah"), bca, "sewa kontrakan", "bulanan",
                     next_occurrence(date(t.year, t.month, 1), "bulanan"))
    db.add_recurring(uid, "income", 8_500_000, cat("Gaji", "income"), bca, "gaji", "bulanan",
                     next_occurrence(date(t.year, t.month, 1), "bulanan"))
    return db


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "data/demo.db"
    Path(path).unlink(missing_ok=True)
    seed(path)
    print("Database demo dibuat:", path)

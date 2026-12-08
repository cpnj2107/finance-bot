"""Pecah satu struk belanja menjadi beberapa transaksi per kategori (berdasarkan barang di struk).

Jumlah semua bagian SELALU sama dengan total struk:
- barang yang tidak terbaca / selisih -> masuk ke kategori utama struk;
- bila jumlah barang melebihi total (diskon, salah baca OCR) -> dibagi proporsional.
"""
from __future__ import annotations

from .categorizer import categorize
from .db import DB


def plan(db: DB, uid: int, items: list, total: float, main_cat_id: int | None) -> dict | None:
    """Return {"groups": [{"category_id","name","icon","amount","items":[(nama, nominal)],"rest"}], "note"}."""
    items = [(str(n), float(v)) for n, v, *_ in items or [] if v and float(v) > 0]
    if len(items) < 2 or not total or total <= 0:
        return None
    main = db.category(main_cat_id) if main_cat_id else None
    if not main or main["type"] != "expense":
        main = db.fallback_category(uid, "expense")
    groups: dict[int, dict] = {}

    def group(cat):
        return groups.setdefault(cat["id"], {"category_id": cat["id"], "name": cat["name"], "icon": cat["icon"],
                                             "raw": 0.0, "items": [], "rest": 0.0})

    for name, v in items:
        cat, conf, _ = categorize(db, uid, name, "expense")
        g = group(cat if conf >= 0.5 else main)
        g["raw"] += v
        g["items"].append((name, v))
    s = sum(g["raw"] for g in groups.values())
    note = ""
    if s > total * 1.005:
        factor = total / s
        for g in groups.values():
            g["amount"] = g["raw"] * factor
        note = (f"Jumlah harga barang ({_rp(s)}) melebihi total struk; dibagi proporsional "
                "(biasanya karena diskon atau salah baca).")
    else:
        for g in groups.values():
            g["amount"] = g["raw"]
        rest = total - s
        if rest >= 1:
            g = group(main)
            g["amount"] = g.get("amount", 0) + rest
            g["rest"] = rest
            note = f"{_rp(rest)} dari barang yang tidak terbaca dimasukkan ke {main['name']}."
    # bulatkan ke rupiah; selisih pembulatan ke kelompok terbesar
    out = sorted(groups.values(), key=lambda g: -g["amount"])
    for g in out:
        g["amount"] = float(round(g["amount"]))
        g.pop("raw", None)
    diff = round(total - sum(g["amount"] for g in out), 2)
    if out and diff:
        out[0]["amount"] = round(out[0]["amount"] + diff, 2)
    out = [g for g in out if g["amount"] > 0]
    return {"groups": out, "note": note}


def _rp(v: float) -> str:
    return "Rp" + f"{v:,.0f}".replace(",", ".")

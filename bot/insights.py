"""Insight terstruktur untuk Beranda web: laju budget, perubahan kategori, dan perubahan harga barang.

Semua berbasis aturan sederhana (tanpa AI). Harga barang dibandingkan dari rincian struk (tabel tx_items):
nama barang dinormalkan dulu (huruf kecil, satuan disamakan: "2 Ltr" = "2l"), lalu harga per satuan
pembelian bulan ini dibandingkan dengan pembelian terakhir sebelum bulan ini (maksimal 12 bulan ke belakang).
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from difflib import SequenceMatcher

from .db import DB
from .utils import NAMA_BULAN, month_range, rupiah

# ambang "signifikan"
CAT_MIN_DIFF = 50_000      # selisih kategori minimal (Rp)
CAT_MIN_PCT = 20           # ... dan minimal 20%
PRICE_MIN_PCT = 5          # harga barang berubah minimal 5%
PRICE_MIN_DIFF = 500       # ... dan minimal Rp500 per satuan
PRICE_MIN_UNIT = 1_000     # abaikan baris di bawah Rp1.000 (sering salah baca OCR)
LOOKBACK_DAYS = 365

_UNITS = [
    (r"(\d+(?:[.,]\d+)?)\s*(?:liter|litre|ltr|lt|l)\b", r"\1l"),
    (r"(\d+(?:[.,]\d+)?)\s*(?:mililiter|ml)\b", r"\1ml"),
    (r"(\d+(?:[.,]\d+)?)\s*(?:kilogram|kilo|kg)\b", r"\1kg"),
    (r"(\d+(?:[.,]\d+)?)\s*(?:gram|grm|gr|g)\b", r"\1g"),
    (r"(\d+(?:[.,]\d+)?)\s*(?:pcs|pc|buah|bh)\b", r"\1pcs"),
]


def norm_item(name: str) -> str:
    """'MINYAK GRG BIMOLI 2 LTR' -> 'minyak grg bimoli 2l'."""
    s = (name or "").lower()
    s = re.sub(r"\s*[×x]\s*\d+(?:[.,]\d+)?\s*$", "", s)          # akhiran jumlah "×2"
    s = re.sub(r"[^a-z0-9.,]+", " ", s)
    for pat, rep in _UNITS:
        s = re.sub(pat, rep, s)
    s = re.sub(r"(?<!\d)[.,]|[.,](?!\d)", " ", s)                 # titik/koma yang bukan desimal
    return " ".join(s.split())


def _numbers(key: str) -> list[str]:
    return re.findall(r"\d+(?:[.,]\d+)?[a-z]*", key)


def _same_item(a: str, b: str) -> bool:
    """Cocok bila nama dinormalkan sama, atau sangat mirip dengan angka/satuan yang identik
    (supaya 'beras 5kg' tidak dianggap sama dengan 'beras 2kg')."""
    if a == b:
        return True
    if _numbers(a) != _numbers(b):
        return False
    return SequenceMatcher(None, a, b).ratio() >= 0.86


def _month_name(d: date, ref: date) -> str:
    n = NAMA_BULAN[d.month]
    return n if d.year == ref.year else f"{n} {d.year}"


def _pct(cur: float, prev: float) -> float | None:
    return None if not prev else (cur - prev) / prev * 100


def _fmt_pct(p: float) -> str:
    return f"{abs(p):.1f}".rstrip("0").rstrip(".").replace(".", ",") + "%"


# ---------------------------------------------------------------------- harga barang
def price_changes(db: DB, uid: int, ref: date, limit: int = 6) -> list[dict]:
    cur_s, _ = month_range(ref.year, ref.month)
    since = (cur_s - timedelta(days=LOOKBACK_DAYS)).isoformat()
    rows = db.q(
        """SELECT i.name, i.qty, i.amount, t.date, COALESCE(NULLIF(t.merchant,''), t.note) store
           FROM tx_items i JOIN transactions t ON t.id=i.tx_id
           WHERE i.user_id=? AND t.type='expense' AND t.date BETWEEN ? AND ?
           ORDER BY t.date""",
        (uid, since, ref.isoformat()))
    cur, past = [], []
    for r in rows:
        qty = r["qty"] or 1
        unit = r["amount"] / qty
        if unit < PRICE_MIN_UNIT:
            continue
        key = norm_item(r["name"])
        if len(key) < 3 or not re.search(r"[a-z]{3}", key):
            continue
        item = {"key": key, "name": r["name"], "unit": unit, "date": date.fromisoformat(r["date"]),
                "store": (r["store"] or "").strip()}
        (cur if item["date"] >= cur_s else past).append(item)

    # pembelian terakhir bulan ini per barang
    latest: dict[str, dict] = {}
    for it in cur:
        latest[it["key"]] = it
    last_by_key: dict[str, dict] = {}
    for p in past:
        last_by_key[p["key"]] = p
    out = []
    for key, now in latest.items():
        before = last_by_key.get(key) or next((p for p in reversed(past) if _same_item(key, p["key"])), None)
        if not before:
            continue
        diff = now["unit"] - before["unit"]
        pct = _pct(now["unit"], before["unit"])
        if pct is None or abs(pct) < PRICE_MIN_PCT or abs(diff) < PRICE_MIN_DIFF:
            continue
        out.append({"name": _pretty(now["name"]), "now": round(now["unit"]), "before": round(before["unit"]),
                    "diff": round(diff), "pct": round(pct, 1), "store": now["store"][:40],
                    "before_date": before["date"].isoformat(), "before_month": _month_name(before["date"], ref)})
    out.sort(key=lambda x: abs(x["pct"]), reverse=True)
    return out[:limit]


def _pretty(name: str) -> str:
    name = re.sub(r"\s*×\s*\d+(?:[.,]\d+)?\s*$", "", name.strip())
    return name.title() if name.isupper() else name


# ---------------------------------------------------------------------- kategori
def category_changes(db: DB, uid: int, ref: date) -> list[dict]:
    """Kategori yang naik/turun signifikan: hari 1..N bulan ini vs hari 1..N bulan lalu."""
    cur_s, _ = month_range(ref.year, ref.month)
    py, pm = (ref.year, ref.month - 1) if ref.month > 1 else (ref.year - 1, 12)
    prev_s, prev_e = month_range(py, pm)
    prev_cut = min(prev_e, prev_s + timedelta(days=ref.day - 1))
    cur = {c["id"]: c for c in db.by_category(uid, cur_s, ref)}
    prev = {c["id"]: c for c in db.by_category(uid, prev_s, prev_cut)}
    out = []
    for cid in set(cur) | set(prev):
        c = cur.get(cid) or prev.get(cid)
        cv = cur[cid]["total"] if cid in cur else 0.0
        pv = prev[cid]["total"] if cid in prev else 0.0
        diff, pct = cv - pv, _pct(cv, pv)
        if abs(diff) < CAT_MIN_DIFF or (pct is not None and abs(pct) < CAT_MIN_PCT):
            continue
        if pct is None and cv < 2 * CAT_MIN_DIFF:
            continue
        out.append({"id": cid, "name": c["name"], "icon": c["icon"], "current": cv, "previous": pv,
                    "diff": diff, "pct": None if pct is None else round(pct, 1)})
    out.sort(key=lambda x: abs(x["diff"]), reverse=True)
    return out


# ---------------------------------------------------------------------- laju budget bulan berjalan
def pace(db: DB, uid: int, ref: date, is_today: bool, budgets: list[dict]) -> dict:
    bs, be = month_range(ref.year, ref.month)
    days = (be - bs).days + 1
    day = (ref - bs).days + 1 if is_today else days
    spent = db.spent(uid, bs, ref if is_today else be)
    total = next((b for b in budgets if b["is_total"]), None)
    if total:
        budget, source = total["amount"], "total"
    else:
        budget = sum(b["amount"] for b in budgets if not b["is_total"]) or None
        source = "kategori" if budget else None
    py, pm = (ref.year, ref.month - 1) if ref.month > 1 else (ref.year - 1, 12)
    ps, pe = month_range(py, pm)
    prev_same = db.spent(uid, ps, min(pe, ps + timedelta(days=day - 1)))
    res = {"month": f"{NAMA_BULAN[ref.month]} {ref.year}", "is_current": is_today, "day": day, "days": days,
           "spent": spent, "budget": budget, "source": source,
           "prev_same": prev_same, "prev_pct": _pct(spent, prev_same)}
    if budget:
        ideal = budget * day / days
        left_days = days - day + (1 if is_today else 0)
        res.update({"ideal": ideal, "vs_ideal": spent - ideal, "remaining": budget - spent,
                    "per_day_left": max(0.0, budget - spent) / left_days if is_today and left_days > 0 else None,
                    "left_days": left_days if is_today else 0})
    return res


# ---------------------------------------------------------------------- gabungan untuk Beranda
def home(db: DB, uid: int, ref: date, budgets: list[dict]) -> dict:
    prices = price_changes(db, uid, ref)
    cats = category_changes(db, uid, ref)
    notes: list[dict] = []
    ups = [c for c in cats if c["diff"] > 0]
    downs = [c for c in cats if c["diff"] < 0]
    same_days = f"{ref.day} hari pertama bulan lalu" if ref.day > 1 else "hari pertama bulan lalu"
    for c in ups[:2]:
        if c["pct"] is None:
            notes.append({"kind": "up", "text": f"{c['name']} {rupiah(c['current'])}, padahal di {same_days} belum ada."})
        else:
            notes.append({"kind": "up", "text": f"{c['name']} naik {_fmt_pct(c['pct'])} dibanding {same_days} "
                                                f"({rupiah(c['previous'])} jadi {rupiah(c['current'])})."})
    p_up = [p for p in prices if p["diff"] > 0]
    p_down = [p for p in prices if p["diff"] < 0]
    for p in p_up[:2]:
        at = f" di {p['store']}" if p["store"] else ""
        notes.append({"kind": "price_up", "text": f"{p['name']}{at} sekarang {rupiah(p['now'])}. "
                                                  f"{p['before_month']} masih {rupiah(p['before'])}."})
    for p in p_down[:1]:
        notes.append({"kind": "price_down", "text": f"{p['name']} turun {rupiah(-p['diff'])} dari {p['before_month']}, "
                                                    f"sekarang {rupiah(p['now'])}."})
    for c in downs[:1]:
        notes.append({"kind": "down", "text": f"{c['name']} turun {_fmt_pct(c['pct'])} dibanding {same_days}."})
    for b in budgets:
        if not b["is_total"] and 0.8 <= b["ratio"] < 1:
            notes.append({"kind": "budget", "text": f"Budget {b['name']} tinggal {rupiah(b['remaining'])} "
                                                    f"({round(b['ratio'] * 100)}% terpakai)."})
        elif not b["is_total"] and b["ratio"] >= 1:
            notes.append({"kind": "budget", "text": f"Budget {b['name']} sudah lewat {rupiah(-b['remaining'])}."})
    notes = notes[:6]

    highlight = None
    if p_up:
        p = p_up[0]
        highlight = {"label": "Harga naik", "title": p["name"],
                     "sub": f"{rupiah(p['now'])}, naik {_fmt_pct(p['pct'])} dari {p['before_month']}"}
    elif ups:
        c = ups[0]
        highlight = {"label": "Naik paling tajam", "title": c["name"],
                     "sub": (f"+{_fmt_pct(c['pct'])} dibanding bulan lalu" if c["pct"] is not None
                             else f"{rupiah(c['current'])}, bulan lalu belum ada")}
    elif p_down:
        p = p_down[0]
        highlight = {"label": "Harga turun", "title": p["name"],
                     "sub": f"{rupiah(p['now'])}, turun {_fmt_pct(p['pct'])} dari {p['before_month']}"}
    return {"notes": notes, "highlight": highlight, "prices": prices, "categories": cats}

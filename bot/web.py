"""Aplikasi web (PWA) + API, tanpa dependensi tambahan (http.server bawaan Python).

Berjalan di thread terpisah bersama bot dan memakai database yang sama, jadi data selalu sinkron
dengan yang dicatat lewat Telegram. Bisa: dashboard, catat, scan struk, edit/hapus, dompet, budget.

Keamanan:
- Login dengan kode sekali pakai yang dikirim bot ke Telegram (lihat webauth.py); sesi = cookie HttpOnly.
- Permintaan tulis wajib header X-Requested-With + Origin yang cocok (anti-CSRF), CSP ketat.
- Default hanya mendengarkan 127.0.0.1; untuk domain publik letakkan di belakang reverse proxy HTTPS
  (Caddy) yang meneruskan ke 127.0.0.1:WEB_PORT.
"""
from __future__ import annotations

import json
import logging
import mimetypes
import re
import socket
import threading
import time
from datetime import date, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config, insights, reports, webapi, webauth
from .db import DB
from .exporter import export_excel
from .utils import NAMA_BULAN, month_range, period_range, today

log = logging.getLogger("financebot.web")
STATIC = Path(__file__).parent / "static"
HARI = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]


# ====================================================================== data
def _period(q: dict) -> tuple[date, date, str]:
    p = q.get("period", "bulan")
    if p == "custom":
        try:
            s = date.fromisoformat(q["start"])
            e = date.fromisoformat(q["end"])
            if e < s:
                s, e = e, s
            return s, e, f"{s:%d/%m/%Y} – {e:%d/%m/%Y}"
        except (KeyError, ValueError):
            pass
    if p == "semua":
        return date(2000, 1, 1), today() + timedelta(days=3650), "Semua waktu"
    if p == "3bulan":
        t = today()
        y, m = t.year, t.month - 2
        while m < 1:
            m += 12
            y -= 1
        s = date(y, m, 1)
        return s, month_range(t.year, t.month)[1], f"3 bulan terakhir ({NAMA_BULAN[m][:3]} – {NAMA_BULAN[t.month][:3]} {t.year})"
    return period_range(p)


def previous_period(s: date, e: date) -> tuple[date, date]:
    """Periode pembanding: bulan/tahun kalender sebelumnya bila periodenya selaras kalender,
    selain itu periode dengan panjang sama tepat sebelum `s`."""
    if s.day == 1 and e == month_range(e.year, e.month)[1]:
        months = (e.year - s.year) * 12 + e.month - s.month + 1
        y, m = s.year, s.month - months
        while m < 1:
            m += 12
            y -= 1
        ps = date(y, m, 1)
        return ps, s - timedelta(days=1)
    length = (e - s).days + 1
    return s - timedelta(days=length), s - timedelta(days=1)


def _same_day(d: date, year: int, month: int) -> date:
    """Tanggal `d.day` di bulan lain, dipotong ke akhir bulan itu (31 Des -> 30 Nov, 29 Feb -> 28 Feb)."""
    return date(year, month, min(d.day, month_range(year, month)[1].day))


def _short(d: date) -> str:
    return f"{d.day} {NAMA_BULAN[d.month][:3]}"


def _span(a: date, b: date) -> str:
    if a.year == b.year and a.month == b.month:
        return f"{a.day}–{b.day} {NAMA_BULAN[a.month][:3]} {a.year}"
    return f"{_short(a)} {a.year if a.year != b.year else ''}".rstrip() + f" – {_short(b)} {b.year}"


def period_compare(db: DB, uid: int, s: date, e: date, t: date, mode: str = "") -> dict:
    """Periode yang dipilih dibanding periode sebelumnya, untuk grafik "dibanding periode lalu".
    minggu: batang per hari vs minggu lalu; bulan: jumlah berjalan per tanggal vs bulan lalu;
    tahun: batang per bulan vs tahun lalu; rentang pilihan: vs rentang sama panjang tepat sebelumnya.
    Periode yang masih berjalan dibandingkan sampai titik yang sama ("to_date")."""
    length = (e - s).days + 1
    if mode not in ("minggu", "bulan", "tahun", "custom"):
        if length == 7 and s.weekday() == 0:
            mode = "minggu"
        elif s.day == 1 and e == month_range(s.year, s.month)[1]:
            mode = "bulan"
        elif (s.month, s.day, e.month, e.day) == (1, 1, 12, 31) and s.year == e.year:
            mode = "tahun"
        else:
            mode = "custom"
    current = s <= t <= e
    last = min(e, t) if s <= t else e          # hari terakhir yang sudah berjalan
    if mode == "bulan":
        py, pm = (s.year - 1, 12) if s.month == 1 else (s.year, s.month - 1)
        ps, pe = month_range(py, pm)
        prev_cut = _same_day(last, py, pm) if current else pe
    elif mode == "tahun":
        ps, pe = date(s.year - 1, 1, 1), date(s.year - 1, 12, 31)
        prev_cut = _same_day(last, s.year - 1, last.month) if current else pe
    else:
        ps, pe = s - timedelta(days=length), s - timedelta(days=1)
        prev_cut = ps + (last - s) if current else pe

    def by_day(a: date, b: date) -> dict:
        out: dict[str, dict] = {}
        for r in db.daily_series(uid, a, b):
            out.setdefault(r["date"], {"income": 0.0, "expense": 0.0})[r["type"]] = r["total"]
        return out

    def days(a: date, b: date, cut: date | None, data: dict) -> dict:
        res = {"income": [], "expense": []}
        d = a
        while d <= b:
            v = data.get(d.isoformat(), {})
            for k in res:
                res[k].append(None if cut and d > cut else round(v.get(k, 0.0), 2))
            d += timedelta(days=1)
        return res

    cur_data, prev_data = by_day(s, e), by_day(ps, pe)
    future_cut = last if s <= t else None      # periode di masa depan: tidak ada nilai
    today_index = (t - s).days if current else None
    kind = "bars"
    if mode == "tahun":
        def months(year: int, data: dict, upto: date | None) -> dict:
            res = {"income": [0.0] * 12, "expense": [0.0] * 12}
            for k, v in data.items():
                m = int(k[5:7]) - 1
                for f in res:
                    res[f][m] += v.get(f, 0.0)
            if upto:
                for f in res:
                    res[f] = [None if i > upto.month - 1 else round(x, 2) for i, x in enumerate(res[f])]
            return res
        labels = [NAMA_BULAN[m][:3] for m in range(1, 13)]
        cur = months(s.year, cur_data, last if current else None)
        prev = months(ps.year, prev_data, None)
        today_index = t.month - 1 if current else None
        cur_label, prev_label = str(s.year), str(ps.year)
        unit = "Bulan"
    elif mode == "bulan":
        kind = "line"
        n = max(length, (pe - ps).days + 1)
        labels = [str(i + 1) for i in range(n)]
        cur, prev = days(s, e, last if current else None, cur_data), days(ps, pe, None, prev_data)
        same_year = s.year == ps.year
        cur_label = NAMA_BULAN[s.month]
        prev_label = NAMA_BULAN[pm] + ("" if same_year else f" {ps.year}")
        unit = "Tanggal"
    else:
        cur, prev = days(s, e, future_cut if current else None, cur_data), days(ps, pe, None, prev_data)
        if mode == "minggu":
            labels = HARI[:]
            cur_label, prev_label = ("Minggu ini", "Minggu lalu") if current else (_span(s, e), _span(ps, pe))
            unit = "Hari"
        else:
            labels = [_short(s + timedelta(days=i)) for i in range(length)]
            cur_label, prev_label = _span(s, e), _span(ps, pe)
            unit = "Tanggal"
        if length > 62:                        # rentang panjang: dijumlah per kelompok hari (≤ 16 batang)
            size = -(-length // 16)
            groups = range(0, length, size)
            labels = [_short(s + timedelta(days=i)) for i in groups]
            def chunk(arr):
                out = []
                for i in groups:
                    part = arr[i:i + size]
                    vals = [v for v in part if v is not None]
                    out.append(round(sum(vals), 2) if vals else None)
                return out
            cur = {k: chunk(v) for k, v in cur.items()}
            prev = {k: chunk(v) for k, v in prev.items()}
            today_index = (t - s).days // size if current else None
            unit = "Mulai"

    cur_to = db.totals(uid, s, last) if s <= t else {"income": 0.0, "expense": 0.0}
    prev_to = db.totals(uid, ps, prev_cut)
    prev_full = db.totals(uid, ps, pe)
    if current and last < e:
        upto = {"minggu": f"Sampai {['Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu'][last.weekday()]}",
                "bulan": f"Sampai tanggal {last.day}",
                "tahun": f"Sampai {last.day} {NAMA_BULAN[last.month]}"}.get(mode, f"Sampai {_short(last)}")
    else:
        upto = None
    return {
        "mode": mode, "kind": kind, "unit": unit, "labels": labels, "today_index": today_index,
        "is_current": current and last < e, "upto": upto,
        "cur_label": cur_label, "prev_label": prev_label,
        "cur_range": _span(s, e), "prev_range": _span(ps, pe),
        "cur": cur, "prev": prev,
        "to_date": {"cur": {k: cur_to[k] for k in ("income", "expense")},
                    "prev": {k: prev_to[k] for k in ("income", "expense")}},
        "prev_full": {k: prev_full[k] for k in ("income", "expense")},
        "cut_label": (_short(last), _short(prev_cut)),
    }


def _pct(cur: float, prev: float) -> float | None:
    return None if not prev else round((cur - prev) / prev * 100, 1)


def summary(db: DB, uid: int, q: dict) -> dict:
    s, e, label = _period(q)
    t = today()
    tot = db.totals(uid, s, e)
    length = (e - s).days + 1
    ps, pe = previous_period(s, e)
    # untuk periode yang sedang berjalan, bandingkan dengan potongan setara periode sebelumnya
    if s <= t <= e:
        elapsed = (t - s).days
        pe = min(pe, ps + timedelta(days=elapsed))
    prev = db.totals(uid, ps, pe)
    days_elapsed = max(1, (min(e, t) - s).days + 1) if s <= t else length
    net = tot["income"] - tot["expense"]

    # dompet
    accounts = []
    icons = {"cash": "💵", "bank": "🏦", "ewallet": "📱", "credit": "💳"}
    d_acc = db.default_account(uid)
    for a in db.accounts(uid):
        accounts.append({"id": a["id"], "name": a["name"], "kind": a["kind"], "icon": icons.get(a["kind"], "💼"),
                         "balance": db.balance(a["id"]), "default": bool(d_acc and d_acc["id"] == a["id"])})
    total_balance = sum(a["balance"] for a in accounts)
    debts = [dict(d) | {"remaining": d["amount"] - d["paid"]} for d in db.debts(uid)]
    hutang = sum(d["remaining"] for d in debts if d["kind"] == "hutang")
    piutang = sum(d["remaining"] for d in debts if d["kind"] == "piutang")

    # deret waktu: harian bila <= 62 hari, selain itu bulanan
    rows = db.daily_series(uid, s, e)
    by_day: dict[str, dict] = {}
    for r in rows:
        by_day.setdefault(r["date"], {"income": 0.0, "expense": 0.0})[r["type"]] = r["total"]
    series, unit = [], "day"
    last = min(e, t) if s <= t else e
    if length <= 62:
        d = s
        while d <= last:
            v = by_day.get(d.isoformat(), {})
            series.append({"key": d.isoformat(), "label": f"{d.day} {NAMA_BULAN[d.month][:3]}",
                           "weekday": HARI[d.weekday()], "expense": v.get("expense", 0.0),
                           "income": v.get("income", 0.0)})
            d += timedelta(days=1)
    else:
        unit = "month"
        agg: dict[str, dict] = {}
        for k, v in by_day.items():
            m = agg.setdefault(k[:7], {"income": 0.0, "expense": 0.0})
            m["income"] += v.get("income", 0)
            m["expense"] += v.get("expense", 0)
        y, m = s.year, s.month
        while date(y, m, 1) <= last:
            k = f"{y}-{m:02d}"
            series.append({"key": k, "label": f"{NAMA_BULAN[m][:3]} {str(y)[2:]}",
                           "expense": agg.get(k, {}).get("expense", 0.0), "income": agg.get(k, {}).get("income", 0.0)})
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)

    # budget (bulan dari tanggal akhir periode, atau bulan ini)
    ref = t if s <= t <= e else e
    bs, be = month_range(ref.year, ref.month)
    bdays = (be - bs).days + 1
    bpassed = min(bdays, (ref - bs).days + 1)
    budgets = []
    for b in db.budgets(uid):
        spent = db.spent(uid, bs, be, b["category_id"])
        proj = (reports.project_spending(db, uid, bs, ref, be, b["category_id"])
                if bpassed >= 3 and ref == t else None)
        budgets.append({
            "name": b["cat_name"] if b["category_id"] else "Total pengeluaran",
            "icon": b["cat_icon"] if b["category_id"] else "🧮", "is_total": b["category_id"] is None,
            "category_id": b["category_id"],
            "amount": b["amount"], "spent": spent, "ratio": spent / b["amount"] if b["amount"] else 0,
            "remaining": b["amount"] - spent,
            "safe_per_day": max(0.0, b["amount"] - spent) / max(1, bdays - bpassed + 1) if ref == t else None,
            "projection": proj,
        })
    budgets.sort(key=lambda x: (not x["is_total"], -x["ratio"]))

    # kumulatif bulan berjalan vs budget total
    cumulative = None
    if length <= 31 and s.day == 1 and e == month_range(s.year, s.month)[1]:
        total_budget = next((b["amount"] for b in budgets if b["is_total"]), None)
        run, pts = 0.0, []
        for p in series:
            run += p["expense"]
            pts.append(round(run, 2))
        cumulative = {"labels": [p["label"] for p in series], "values": pts, "budget": total_budget,
                      "days_in_month": length}

    # tren 12 bulan
    trend = []
    y, m = t.year, t.month
    months = []
    for _ in range(12):
        months.append((y, m))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    for y, m in reversed(months):
        ms, me = month_range(y, m)
        tt = db.totals(uid, ms, me)
        cur = (y, m) == (t.year, t.month)
        trend.append({"label": f"{NAMA_BULAN[m][:3]} {str(y)[2:]}" + ("*" if cur else ""), "income": tt["income"],
                      "expense": tt["expense"], "partial": cur})
    while trend and not trend[0]["income"] and not trend[0]["expense"]:
        trend.pop(0)  # buang bulan kosong di awal

    goals = []
    for g in db.goals(uid):
        need = None
        if g["deadline"]:
            dl = date.fromisoformat(g["deadline"])
            months_left = max(1, (dl.year - t.year) * 12 + dl.month - t.month)
            need = max(0.0, g["target"] - g["saved"]) / months_left
        goals.append({"id": g["id"], "name": g["name"], "target": g["target"], "saved": g["saved"],
                      "deadline": g["deadline"], "need_per_month": need})

    recurring = [{"note": r["note"], "amount": r["amount"], "type": r["type"], "freq": r["freq"],
                  "next": r["next_date"], "icon": r["cat_icon"] or ""} for r in db.recurring(uid)][:6]

    insight_html = reports.insights(db, uid, ref).replace("\n", "<br>")
    pace = insights.pace(db, uid, ref, ref == t, budgets)
    home = insights.home(db, uid, ref, budgets)

    # ---------- perbandingan kategori: periode ini vs periode pembanding
    cur_c = {c["id"]: c for c in db.by_category(uid, s, min(e, t) if s <= t else e, "expense")}
    prev_c = {c["id"]: c for c in db.by_category(uid, ps, pe, "expense")}
    cat_compare = []
    for cid in set(cur_c) | set(prev_c):
        c = cur_c.get(cid) or prev_c.get(cid)
        cur_v = cur_c[cid]["total"] if cid in cur_c else 0.0
        prev_v = prev_c[cid]["total"] if cid in prev_c else 0.0
        cat_compare.append({"id": cid, "name": c["name"], "icon": c["icon"], "current": cur_v, "previous": prev_v,
                            "diff": cur_v - prev_v, "pct": _pct(cur_v, prev_v)})
    cat_compare.sort(key=lambda x: max(x["current"], x["previous"]), reverse=True)

    # ---------- tren per kategori (12 bulan)
    first_ym = f"{months[-1][0]}-{months[-1][1]:02d}"
    rows_ct = db.q(
        """SELECT substr(t.date,1,7) ym, t.category_id cid, SUM(t.amount) total FROM transactions t
           WHERE t.user_id=? AND t.type='expense' AND substr(t.date,1,7)>=? GROUP BY ym, cid""",
        (uid, first_ym))
    ym_list = [f"{y}-{m:02d}" for y, m in reversed(months)]
    # buang bulan kosong di awal (sama seperti tren)
    used = {r["ym"] for r in rows_ct}
    while ym_list and ym_list[0] not in used:
        ym_list.pop(0)
    per_cat: dict[int, dict] = {}
    for r in rows_ct:
        if r["cid"] is None or r["ym"] not in ym_list:
            continue
        per_cat.setdefault(r["cid"], {})[r["ym"]] = r["total"]
    cat_trend = []
    for cid, vals in per_cat.items():
        c = db.category(cid)
        if not c:
            continue
        series_v = [round(vals.get(ym, 0.0), 2) for ym in ym_list]
        cat_trend.append({"id": cid, "name": c["name"], "icon": c["icon"], "values": series_v,
                          "total": sum(series_v), "avg": sum(series_v) / max(1, len(series_v))})
    cat_trend.sort(key=lambda x: x["total"], reverse=True)

    return {
        "period": {"start": s.isoformat(), "end": e.isoformat(), "label": label, "days": length,
                   "days_elapsed": days_elapsed, "is_current": s <= t <= e},
        "totals": {"income": tot["income"], "expense": tot["expense"], "net": net, "count": tot["count"],
                   "savings_rate": (net / tot["income"] * 100) if tot["income"] else None,
                   "avg_per_day": tot["expense"] / days_elapsed if tot["expense"] else 0,
                   "projection": (reports.project_spending(db, uid, s, t, e)
                                  if (s <= t <= e and days_elapsed >= 3 and length > 7) else None)},
        "compare": {"income": _pct(tot["income"], prev["income"]), "expense": _pct(tot["expense"], prev["expense"]),
                    "prev_start": ps.isoformat(), "prev_end": pe.isoformat(),
                    "cur_end": (min(e, t) if s <= t <= e else e).isoformat()},
        "category_compare": cat_compare,
        "category_trend": {"labels": [f"{NAMA_BULAN[int(ym[5:])][:3]} {ym[2:4]}" + ("*" if ym == f"{t:%Y-%m}" else "")
                                      for ym in ym_list],
                           "partial_last": bool(ym_list) and ym_list[-1] == f"{t:%Y-%m}",
                           "categories": cat_trend},
        "balance": {"total": total_balance, "net_worth": total_balance + piutang - hutang, "hutang": hutang,
                    "piutang": piutang},
        "accounts": accounts,
        "categories": [dict(id=c["id"], name=c["name"], icon=c["icon"], total=c["total"], n=c["n"])
                       for c in db.by_category(uid, s, e, "expense")],
        "income_categories": [dict(name=c["name"], icon=c["icon"], total=c["total"], n=c["n"])
                              for c in db.by_category(uid, s, e, "income")],
        "series": {"unit": unit, "points": series},
        "cumulative": cumulative,
        "budgets": budgets,
        "budget_month": f"{NAMA_BULAN[ref.month]} {ref.year}",
        "trend": trend,
        "period_compare": period_compare(db, uid, s, e, t, q.get("mode", "")),
        "top": [dict(name=m["m"] or "-", total=m["total"], n=m["n"]) for m in db.top_merchants(uid, s, e, 5)],
        "goals": goals,
        "debts": [{"id": d["id"], "kind": d["kind"], "person": d["person"], "remaining": d["remaining"],
                   "amount": d["amount"], "due": d["due"], "note": d["note"]} for d in debts],
        "recurring": recurring,
        "insight_html": insight_html,
        "pace": pace,
        "insights": home,
        "generated_at": time.strftime("%H:%M:%S"),
    }


def transactions(db: DB, uid: int, q: dict) -> dict:
    s, e, _ = _period(q)
    per = 25
    page = max(0, int(q.get("page", 0) or 0))
    filt = dict(search=q.get("q") or None, type_=q.get("type") or None,
                category_id=int(q["cat"]) if q.get("cat") else None,
                account_id=int(q["acc"]) if q.get("acc") else None)
    rows = db.list_tx(uid, s, e, limit=per + 1, offset=page * per, **filt)
    allrows = db.list_tx(uid, s, e, limit=0, **filt)
    out = [webapi.tx_json(t) for t in rows[:per]]
    return {"rows": out, "page": page, "has_more": len(rows) > per, "count": len(allrows),
            "sum_expense": sum(t["amount"] for t in allrows if t["type"] == "expense"),
            "sum_income": sum(t["amount"] for t in allrows if t["type"] == "income")}


def recent(db: DB, uid: int, q: dict) -> dict:
    """Transaksi terakhir dicatat untuk Beranda: jam catat (WIB), sumber, jumlah barang struk."""
    from datetime import datetime, timezone
    from .utils import TZ
    try:
        limit = max(1, min(50, int(q.get("limit", 8) or 8)))
    except (TypeError, ValueError):
        limit = 8
    offset = max(0, int(q.get("offset", 0) or 0))
    type_ = q.get("type") if q.get("type") in ("expense", "income", "transfer") else None
    rows = db.recent_tx(uid, limit + 1, offset, type_)
    out = []
    for t in rows[:limit]:
        d = webapi.tx_json(t)
        try:
            ca = datetime.fromisoformat(t["created_at"]).replace(tzinfo=timezone.utc).astimezone(TZ)
            d["created_at"] = ca.strftime("%Y-%m-%dT%H:%M")
        except (TypeError, ValueError):
            d["created_at"] = None
        d["n_items"] = t["n_items"]
        out.append(d)
    return {"rows": out, "has_more": len(rows) > limit}


def meta(db: DB, uid: int) -> dict:
    u = db.user(uid)
    d_acc = db.default_account(uid)
    icons = {"cash": "💵", "bank": "🏦", "ewallet": "📱", "credit": "💳"}
    return {
        "uid": uid, "name": (u["name"] if u else "") or "", "version": config.app_version(),
        "categories": [{"id": c["id"], "name": c["name"], "icon": c["icon"], "type": c["type"]}
                       for c in db.categories(uid)],
        "accounts": [{"id": a["id"], "name": a["name"], "kind": a["kind"], "icon": icons.get(a["kind"], "💼"),
                      "balance": db.balance(a["id"]), "default": bool(d_acc and d_acc["id"] == a["id"]),
                      "archived": bool(a["archived"])}
                     for a in db.accounts(uid, include_archived=True)],
        "default_account_id": d_acc["id"] if d_acc else None,
    }


def _visible_users(db: DB):
    users = db.all_users()
    if config.ALLOWED_USER_IDS:
        order = {i: n for n, i in enumerate(config.ALLOWED_USER_ID_LIST)}
        users = sorted([u for u in users if u["id"] in config.ALLOWED_USER_IDS], key=lambda u: order[u["id"]])
    return users


CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
       "form-action 'self'; manifest-src 'self'; worker-src 'self'")
COOKIE = "fb_sess"
ID_ROUTE = re.compile(r"^/api/(tx|accounts)/(\d+)(?:/(adjust|default))?$")


class Handler(BaseHTTPRequestHandler):
    db: DB = None  # diisi saat start
    auth_off = False
    server_version = "FinanceApp/2.0"
    timeout = 120  # detik; koneksi menggantung diputus
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # senyapkan log akses
        log.debug("%s - %s", self.client_ip(), fmt % args)

    # ---------------------------------------------------------- helpers
    def from_proxy(self) -> bool:
        return self.client_address[0] in ("127.0.0.1", "::1")

    def client_ip(self) -> str:
        if self.from_proxy():
            fwd = self.headers.get("CF-Connecting-IP") or (self.headers.get("X-Forwarded-For") or "").split(",")[0]
            if fwd.strip():
                return fwd.strip()
        return self.client_address[0]

    def is_https(self) -> bool:
        return self.from_proxy() and (self.headers.get("X-Forwarded-Proto", "").lower() == "https"
                                      or bool(self.headers.get("CF-Connecting-IP")))

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None, cache: str = "no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Permissions-Policy", "geolocation=(), microphone=(), payment=()")
        if self.is_https():
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200, extra=None):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode(),
                   "application/json; charset=utf-8", extra)

    def _token(self) -> str | None:
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return c[COOKIE].value if COOKIE in c else None

    def _session_uid(self) -> int | None:
        if self.auth_off:
            users = _visible_users(self.db)
            return users[0]["id"] if users else None
        return webauth.session_user(self.db, self._token())

    def _cookie(self, token: str, max_age: int) -> str:
        secure = "; Secure" if self.is_https() else ""
        return f"{COOKIE}={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={max_age}{secure}"

    def _read_body(self, path: str) -> bytes:
        """Baca seluruh body di awal (wajib, agar koneksi keep-alive tidak tercemar sisa body)."""
        try:
            n = int(self.headers.get("Content-Length", 0) or 0)
        except ValueError:
            n = 0
        limit = webapi.MAX_UPLOAD if path in ("/api/scan", "/api/inbox") else 64 * 1024
        if n > limit:
            self.close_connection = True
            raise webapi.ApiError("Data terlalu besar" + (" (maks 15 MB)" if path == "/api/scan" else ""), 413)
        if n < 0:
            self.close_connection = True
            return b""
        return self.rfile.read(n) if n else b""

    def _json_body(self) -> dict:
        try:
            data = json.loads(self._raw.decode() or "{}")
        except ValueError:
            raise webapi.ApiError("Format data tidak valid") from None
        if not isinstance(data, dict):
            raise webapi.ApiError("Format data tidak valid")
        return data

    def _csrf_ok(self) -> bool:
        """Tulis data hanya dari aplikasi sendiri: header khusus (tak bisa dikirim situs lain tanpa CORS)
        + Origin (bila ada) harus sama dengan host yang diakses."""
        if self.headers.get("X-Requested-With") != "fetch":
            return False
        origin = self.headers.get("Origin")
        if origin:
            host = self.headers.get("X-Forwarded-Host") if self.from_proxy() else None
            host = host or self.headers.get("Host", "")
            if urlparse(origin).netloc != host:
                return False
        return True

    # ---------------------------------------------------------- routing
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _dispatch(self, method: str):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        path = url.path
        self._raw = b""
        try:
            if method not in ("GET", "HEAD"):
                self._raw = self._read_body(path)
            if method in ("GET", "HEAD"):
                if path in ("/", "/index.html", "/app"):
                    return self._static("app.html")
                if path in ("/manifest.webmanifest", "/sw.js"):
                    return self._static(path.lstrip("/"))
                if path.startswith("/static/icons/"):
                    from .icons import png
                    data = png(path.rsplit("/", 1)[-1], config.WEB_APP_COLOR)
                    if data:
                        return self._send(200, data, "image/png", cache="public, max-age=604800")
                    return self._send(404, b"not found", "text/plain")
                if path.startswith("/static/"):
                    return self._static(path[len("/static/"):])
                if path == "/healthz":
                    return self._json({"ok": True})
            if path == "/api/inbox" and method == "POST":     # dari Google Apps Script (kunci rahasia)
                from . import inbox
                tg = inbox.key_owner(self.db, self.headers.get("X-Inbox-Key"))
                if not tg:
                    time.sleep(1)
                    return self._json({"error": "Kunci tidak valid. Buat skrip baru dengan /gmail di bot."}, 401)
                data = self._json_body()
                return self._json(inbox.receive(self.db, tg, data.get("messages") or []))
            if method != "GET" and not self._csrf_ok():
                return self._json({"error": "Permintaan ditolak (CSRF)."}, 403)

            # ---- login (tanpa sesi)
            if path == "/api/auth" and method == "GET":
                return self._json({"mode": webauth.mode()})
            if path == "/api/login/passcode" and method == "POST":
                if webauth.mode() != "passcode":
                    return self._json({"error": "Login passcode belum diaktifkan."}, 400)
                uid, err = webauth.login_passcode(self.db, str(self._json_body().get("passcode", "")),
                                                  self.client_ip(), self.headers.get("User-Agent", ""))
                if not uid:
                    time.sleep(1)
                    return self._json({"error": err}, 429 if "Tunggu" in err else 401)
                token = webauth.create_session(self.db, uid, self.headers.get("User-Agent", ""))
                return self._json({"ok": True}, extra={
                    "Set-Cookie": self._cookie(token, config.WEB_SESSION_DAYS * 86400)})
            if path.startswith("/api/login/") and webauth.mode() == "passcode":
                return self._json({"error": "Gunakan passcode untuk masuk."}, 400)
            if path == "/api/login/request" and method == "POST":
                ok, msg = webauth.request_code(self.db, self.client_ip(), self.headers.get("User-Agent", ""))
                return self._json({"ok": ok, "message": msg}, 200 if ok else 429)
            if path == "/api/login/verify" and method == "POST":
                if webauth.locked():
                    return self._json({"error": "Terlalu banyak percobaan. Tunggu 15 menit."}, 429)
                uid = webauth.verify_code(str(self._json_body().get("code", "")))
                if not uid:
                    time.sleep(1)
                    return self._json({"error": "Kode salah atau kedaluwarsa."}, 401)
                from .book import book_uid
                uid = book_uid(uid)
                token = webauth.create_session(self.db, uid, self.headers.get("User-Agent", ""))
                return self._json({"ok": True}, extra={
                    "Set-Cookie": self._cookie(token, config.WEB_SESSION_DAYS * 86400)})
            if path == "/api/logout" and method == "POST":
                webauth.end_session(self.db, self._token())
                return self._json({"ok": True}, extra={"Set-Cookie": self._cookie("", 0)})

            uid = self._session_uid()
            if uid is None:
                return self._json({"error": "unauthorized", "auth": not self.auth_off}, 401)
            return self._route(method, path, q, uid)
        except webapi.ApiError as e:
            self._json({"error": str(e)}, e.code)
        except Exception:  # noqa: BLE001
            log.exception("web error %s %s", method, path)
            self._json({"error": "Terjadi kesalahan di server."}, 500)

    def _route(self, method: str, path: str, q: dict, uid: int):
        db = self.db
        if method == "GET":
            if path == "/api/me":
                return self._json(meta(db, uid))
            if path == "/api/meta":
                return self._json(meta(db, uid))
            if path == "/api/summary":
                return self._json(summary(db, uid, q))
            if path == "/api/tx":
                return self._json(transactions(db, uid, q))
            if path == "/api/recent":
                return self._json(recent(db, uid, q))
            if path == "/receipt":
                return self._receipt(uid, q)
            if path == "/laporan.pdf":
                from . import pdfreport
                s, e, _ = _period(q)
                data = pdfreport.build(db, uid, s, min(e, max(s, today())))
                return self._send(200, data, "application/pdf",
                                  {"Content-Disposition": f'attachment; filename="{pdfreport.filename(s, e)}"'})
            if path == "/export.xlsx":
                s, e, _ = _period(q)
                data = export_excel(db, uid, s, e)
                return self._send(200, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  {"Content-Disposition": f'attachment; filename="Keuangan_{s:%Y%m%d}-{e:%Y%m%d}.xlsx"'})
        m = ID_ROUTE.match(path)
        if m:
            kind, ident, action = m.group(1), int(m.group(2)), m.group(3)
            if kind == "tx" and not action:
                if method == "GET":
                    return self._json(webapi.get_tx(db, uid, ident))
                if method == "PUT":
                    return self._json(webapi.update_tx(db, uid, ident, self._json_body()))
                if method == "DELETE":
                    return self._json(webapi.delete_tx(db, uid, ident))
            if kind == "accounts":
                if action == "adjust" and method == "POST":
                    return self._json(webapi.adjust_account(db, uid, ident, self._json_body()))
                if action == "default" and method == "POST":
                    return self._json(webapi.set_default_account(db, uid, ident))
                if not action and method == "DELETE":
                    return self._json(webapi.archive_account(db, uid, ident))
        if method == "POST":
            if path == "/api/tx":
                return self._json(webapi.create_tx(db, uid, self._json_body()))
            if path == "/api/quick":
                return self._json(webapi.quick(db, uid, self._json_body()))
            if path == "/api/scan":
                return self._json(webapi.scan(db, uid, self._raw, q.get("name", "upload"),
                                              self.headers.get("Content-Type", "")))
            if path == "/api/accounts":
                return self._json(webapi.add_account(db, uid, self._json_body()))
            if path == "/api/gmail":
                from . import inbox
                if not config.WEB_PUBLIC_URL:
                    raise webapi.ApiError("Butuh domain HTTPS (sudo financebot domain …)")
                key = inbox.new_key(db, uid)
                return self._json({"script": inbox.script_text(config.WEB_PUBLIC_URL + "/api/inbox", key)})
            if path == "/api/budgets":
                return self._json(webapi.set_budget(db, uid, self._json_body()))
        if method == "DELETE" and path == "/api/budgets":
            return self._json(webapi.delete_budget(db, uid, q))
        self._json({"error": "not found"}, 404)

    def _static(self, name: str):
        f = (STATIC / name).resolve()
        if STATIC.resolve() not in f.parents or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if f.suffix == ".webmanifest":
            ctype = "application/manifest+json"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/manifest+json"):
            ctype += "; charset=utf-8"
        extra = {"Service-Worker-Allowed": "/"} if name == "sw.js" else None
        body = f.read_bytes()
        if name in ("app.html", "manifest.webmanifest"):   # nama & warna per bot
            body = (body.decode().replace("{{APP_NAME}}", _html_attr(config.WEB_APP_NAME))
                    .replace("{{APP_COLOR}}", config.WEB_APP_COLOR)).encode()
        # aset diperiksa ulang tiap dimuat (ETag-lite lewat no-cache) agar update langsung terlihat
        self._send(200, body, ctype, extra, cache="no-cache")

    def _receipt(self, uid: int, q: dict):
        t = self.db.get_tx(int(q.get("id", 0) or 0), uid)
        if not t or not t["receipt_path"]:
            return self._send(404, b"not found", "text/plain")
        f = resolve_receipt(t["receipt_path"], uid)
        if config.RECEIPT_DIR.resolve() not in f.parents or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        ctype = "application/pdf" if f.suffix.lower() == ".pdf" else "image/jpeg"
        self._send(200, f.read_bytes(), ctype, cache="private, max-age=3600")


def _html_attr(s: str) -> str:
    """Aman untuk HTML maupun JSON (manifest): buang karakter khusus."""
    return re.sub(r"[<>&\"'\\]", "", s)


def resolve_receipt(stored: str, uid: int) -> Path:
    """Path file bukti. Bila database dipindah dari Windows ke Linux (atau folder berubah),
    path lama 'D:\\finance-bot\\data\\receipts\\123\\x.jpg' dicari ulang di RECEIPT_DIR/<uid>/x.jpg."""
    from pathlib import PureWindowsPath

    p = Path(stored)
    if p.is_file():
        return p.resolve()
    name = PureWindowsPath(stored).name if "\\" in stored else p.name
    return (config.RECEIPT_DIR / str(uid) / name).resolve()


# ====================================================================== start
_server: ThreadingHTTPServer | None = None


def lan_ip() -> str | None:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # tidak benar-benar mengirim paket
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def urls() -> list[str]:
    if not _server:
        return []
    port = _server.server_address[1]
    out = [config.WEB_PUBLIC_URL] if config.WEB_PUBLIC_URL else []
    out.append(f"http://localhost:{port}")
    if _server.server_address[0] == "0.0.0.0":
        ip = lan_ip()
        if ip:
            out.append(f"http://{ip}:{port}")
    return out


def start(db: DB) -> ThreadingHTTPServer | None:
    global _server
    if not config.WEB_ENABLED:
        return None
    host, port = config.WEB_HOST, config.WEB_PORT
    auth_off = config.WEB_AUTH == "off"
    if auth_off and host not in ("127.0.0.1", "localhost"):
        log.warning("WEB_AUTH=off hanya diizinkan untuk 127.0.0.1 — login Telegram tetap diwajibkan.")
        auth_off = False
    if config.WEB_PIN:
        log.info("WEB_PIN tidak dipakai lagi: login aplikasi web kini memakai kode dari bot Telegram.")
    webauth.ensure_schema(db)
    Handler.db, Handler.auth_off = db, auth_off
    try:
        _server = ThreadingHTTPServer((host, port), Handler)
    except OSError as e:
        log.error("Aplikasi web gagal berjalan di port %s: %s (ganti WEB_PORT di .env)", port, e)
        return None
    _server.daemon_threads = True
    threading.Thread(target=_server.serve_forever, name="webapp", daemon=True).start()
    for u in urls():
        log.info("Aplikasi web: %s", u)
    return _server


def stop():
    if _server:
        _server.shutdown()
